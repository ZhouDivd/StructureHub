using System.Globalization;
using StructAI.Core;

namespace StructAI.Cad;

internal static class CadTopologyRepair
{
    internal static List<RawLineElement> AlignBeamsToColumnCenterAxes(
        List<RawLineElement> beams,
        List<(double X, double Y)> columnCenters)
    {
        var updated = beams
            .Select(b => new RawLineElement(
                (double[])b.Start.Clone(),
                (double[])b.End.Clone(),
                new Dictionary<string, string>(b.UserText, StringComparer.OrdinalIgnoreCase),
                b.LayerName,
                b.ObjectName))
            .ToList();

        // Group beams by direction angle, then cluster within 0.12 m perpendicular bands
        var byAngle = new Dictionary<int, List<(int Index, double Ux, double Uy, double Nx, double Ny, double U0, double U1, double V)>>();
        for (int i = 0; i < updated.Count; i++)
        {
            var b = updated[i];
            double dx = b.End[0] - b.Start[0];
            double dy = b.End[1] - b.Start[1];
            double len = Math.Sqrt(dx * dx + dy * dy);
            if (len < 1e-6) continue;
            double ux = dx / len, uy = dy / len;
            if (ux < -1e-6 || (Math.Abs(ux) <= 1e-6 && uy < 0))
            {
                ux = -ux;
                uy = -uy;
            }
            double nx = -uy, ny = ux;
            double uA = b.Start[0] * ux + b.Start[1] * uy;
            double uB = b.End[0] * ux + b.End[1] * uy;
            double v = 0.5 * ((b.Start[0] * nx + b.Start[1] * ny) + (b.End[0] * nx + b.End[1] * ny));
            int angKey = (int)Math.Round(Math.Atan2(uy, ux) * 180.0 / Math.PI);
            if (!byAngle.TryGetValue(angKey, out var list))
            {
                list = new();
                byAngle[angKey] = list;
            }
            list.Add((i, ux, uy, nx, ny, Math.Min(uA, uB), Math.Max(uA, uB), v));
        }

        var shiftedBands = new List<(double Ux, double Uy, double Nx, double Ny, double VOld, double VAxis, double MinU, double MaxU)>();

        foreach (var kv in byAngle)
        {
            var sorted = kv.Value.OrderBy(x => x.V).ToList();
            int startIdx = 0;
            while (startIdx < sorted.Count)
            {
                int endIdx = startIdx + 1;
                while (endIdx < sorted.Count && Math.Abs(sorted[endIdx].V - sorted[endIdx - 1].V) <= 0.12)
                {
                    endIdx++;
                }

                var cluster = sorted.GetRange(startIdx, endIdx - startIdx);
                startIdx = endIdx;

                double clusterV = cluster.Average(c => c.V);
                double ux = cluster[0].Ux, uy = cluster[0].Uy;
                double nx = cluster[0].Nx, ny = cluster[0].Ny;

                // Collect columns within +/- 0.52m laterally whose longitudinal position overlaps at least one span
                var colBuckets = new Dictionary<long, List<double>>();
                foreach (var col in columnCenters)
                {
                    double vc = col.X * nx + col.Y * ny;
                    if (Math.Abs(vc - clusterV) > 0.52) continue;
                    double uc = col.X * ux + col.Y * uy;
                    bool overlapsSpan = cluster.Any(seg => uc >= seg.U0 - 0.85 && uc <= seg.U1 + 0.85);
                    if (!overlapsSpan) continue;

                    long vBucket = (long)Math.Round(vc / 0.05);
                    if (!colBuckets.TryGetValue(vBucket, out var vList))
                    {
                        vList = new();
                        colBuckets[vBucket] = vList;
                    }
                    vList.Add(vc);
                }

                if (colBuckets.Count == 0) continue;

                // Pick the column axis line with the highest column count (tie-break: closest to clusterV)
                var bestRow = colBuckets.Values
                    .OrderByDescending(list => list.Count)
                    .ThenBy(list => Math.Abs(list.Average() - clusterV))
                    .First();
                double vAxis = bestRow.Average();

                foreach (var seg in cluster)
                {
                    double deltaV = seg.V - vAxis;
                    if (Math.Abs(deltaV) <= 1.0e-4) continue;

                    var b = updated[seg.Index];
                    double offGx = deltaV * nx;
                    double offGy = deltaV * ny;

                    b.Start[0] -= offGx;
                    b.Start[1] -= offGy;
                    b.End[0] -= offGx;
                    b.End[1] -= offGy;

                    if (Math.Abs(deltaV) > 0.002)
                    {
                        double beta = b.UserText.TryGetValue("str.beta", out var betaStr)
                            && double.TryParse(betaStr, NumberStyles.Float, CultureInfo.InvariantCulture, out double parsedBeta)
                            ? parsedBeta
                            : 0.0;
                        var axes = LocalAxesCalculator.ComputeCsiAxes(b.Start, b.End, beta);
                        double o1 = offGx * axes.E1[0] + offGy * axes.E1[1];
                        double o2 = offGx * axes.E2[0] + offGy * axes.E2[1];
                        double o3 = offGx * axes.E3[0] + offGy * axes.E3[1];
                        double[] existing = b.UserText.TryGetValue("str.offset", out var offStr)
                            ? UserTextParser.ParseLocalOffset(offStr)
                            : new double[3];
                        b.UserText["str.offset"] = string.Format(
                            CultureInfo.InvariantCulture,
                            "{0:0.####},{1:0.####},{2:0.####}",
                            existing[0] + o1,
                            existing[1] + o2,
                            existing[2] + o3);
                    }
                }
                if (Math.Abs(clusterV - vAxis) > 0.02)
                {
                    shiftedBands.Add((
                        ux, uy, nx, ny,
                        clusterV, vAxis,
                        cluster.Min(s => s.U0) - 0.5,
                        cluster.Max(s => s.U1) + 0.5));
                }
            }
        }

        // Trim any perpendicular beam end that overshot into the physical-to-axis shift band of a moved perimeter beam
        if (shiftedBands.Count > 0)
        {
            for (int i = 0; i < updated.Count; i++)
            {
                var b = updated[i];
                double dx = b.End[0] - b.Start[0];
                double dy = b.End[1] - b.Start[1];
                double len = Math.Sqrt(dx * dx + dy * dy);
                if (len < 1e-6) continue;
                double bux = dx / len, buy = dy / len;

                foreach (var band in shiftedBands)
                {
                    if (Math.Abs(bux * band.Ux + buy * band.Uy) > 0.25) continue; // Only orthogonal crossing beams
                    double shiftSign = band.VOld - band.VAxis; // >0 if physical beam was on +n side of axis
                    double bandSpan = Math.Abs(shiftSign) + 0.25;

                    foreach (var pt in new[] { b.Start, b.End })
                    {
                        double u = pt[0] * band.Ux + pt[1] * band.Uy;
                        if (u < band.MinU || u > band.MaxU) continue;
                        double v = pt[0] * band.Nx + pt[1] * band.Ny;
                        double dvFromAxis = v - band.VAxis;
                        if (dvFromAxis * shiftSign > 0 && Math.Abs(dvFromAxis) <= bandSpan)
                        {
                            pt[0] -= dvFromAxis * band.Nx;
                            pt[1] -= dvFromAxis * band.Ny;
                        }
                    }
                }
            }
        }

        return updated;
    }

    internal static List<RawLineElement> ExtendSetbackBeams(
        List<RawLineElement> beams,
        List<(double X, double Y)> columnCenters,
        double extendTolM)
    {
        var updated = beams
            .Select(b => new RawLineElement(
                (double[])b.Start.Clone(),
                (double[])b.End.Clone(),
                new Dictionary<string, string>(b.UserText, StringComparer.OrdinalIgnoreCase),
                b.LayerName,
                b.ObjectName))
            .ToList();

        const double colCellSize = 1.0;
        var colGrid = CadAnnotationParser.BuildSpatialPointBucket(columnCenters, colCellSize);
        var snappedToColumnCenter = new bool[updated.Count, 2];

        // Pass 1: Snap concentric beam ends onto column centers (perp <= 0.08 m).
        // Eccentric perimeter beams (0.08 < perp <= 0.55 m) stay strictly straight on their CAD axis!
        if (columnCenters.Count > 0)
        {
            for (int i = 0; i < updated.Count; i++)
            {
                var b = updated[i];
                for (int endIdx = 0; endIdx < 2; endIdx++)
                {
                    double[] pt = endIdx == 0 ? b.Start : b.End;
                    double[] other = endIdx == 0 ? b.End : b.Start;
                    double dx = pt[0] - other[0];
                    double dy = pt[1] - other[1];
                    double len = Math.Sqrt(dx * dx + dy * dy);
                    if (len < 1e-6) continue;
                    double ux = dx / len;
                    double uy = dy / len;

                    long gx = (long)Math.Floor(pt[0] / colCellSize);
                    long gy = (long)Math.Floor(pt[1] / colCellSize);
                    int cellSpan = (int)Math.Ceiling(extendTolM / colCellSize) + 1;

                    double bestDist = double.PositiveInfinity;
                    (double X, double Y)? bestCol = null;

                    for (long ix = gx - cellSpan; ix <= gx + cellSpan; ix++)
                    {
                        for (long iy = gy - cellSpan; iy <= gy + cellSpan; iy++)
                        {
                            if (!colGrid.TryGetValue((ix, iy), out var cols)) continue;
                            foreach (var c in cols)
                            {
                                double vx = c.X - pt[0];
                                double vy = c.Y - pt[1];
                                double proj = vx * ux + vy * uy;
                                double perp = Math.Abs(vx * (-uy) + vy * ux);
                                double dist = Math.Sqrt(vx * vx + vy * vy);
                                if (dist <= 0.005)
                                {
                                    snappedToColumnCenter[i, endIdx] = true;
                                    bestCol = null;
                                    break;
                                }
                                if (proj >= -0.05 && proj <= extendTolM && perp <= 0.08 && dist < bestDist)
                                {
                                    bestDist = dist;
                                    bestCol = c;
                                }
                            }
                            if (snappedToColumnCenter[i, endIdx]) break;
                        }
                        if (snappedToColumnCenter[i, endIdx]) break;
                    }

                    if (!snappedToColumnCenter[i, endIdx] && bestCol.HasValue)
                    {
                        pt[0] = bestCol.Value.X;
                        pt[1] = bestCol.Value.Y;
                        snappedToColumnCenter[i, endIdx] = true;
                    }
                }
            }
        }

        // Pass 2: Extend remaining free ends strictly along ray u onto perpendicular/crossing beam segments
        double rayMaxM = extendTolM;
        const double segCellSize = 2.0;
        var segGrid = new Dictionary<(long, long), List<int>>();
        for (int i = 0; i < updated.Count; i++)
        {
            var b = updated[i];
            long minGx = (long)Math.Floor((Math.Min(b.Start[0], b.End[0]) - rayMaxM) / segCellSize);
            long maxGx = (long)Math.Floor((Math.Max(b.Start[0], b.End[0]) + rayMaxM) / segCellSize);
            long minGy = (long)Math.Floor((Math.Min(b.Start[1], b.End[1]) - rayMaxM) / segCellSize);
            long maxGy = (long)Math.Floor((Math.Max(b.Start[1], b.End[1]) + rayMaxM) / segCellSize);
            for (long gx = minGx; gx <= maxGx; gx++)
            {
                for (long gy = minGy; gy <= maxGy; gy++)
                {
                    var key = (gx, gy);
                    if (!segGrid.TryGetValue(key, out var list))
                    {
                        list = new List<int>();
                        segGrid[key] = list;
                    }
                    list.Add(i);
                }
            }
        }

        for (int i = 0; i < updated.Count; i++)
        {
            var b = updated[i];
            for (int endIdx = 0; endIdx < 2; endIdx++)
            {
                if (snappedToColumnCenter[i, endIdx]) continue;
                double[] pt = endIdx == 0 ? b.Start : b.End;
                double[] other = endIdx == 0 ? b.End : b.Start;
                double dx = pt[0] - other[0];
                double dy = pt[1] - other[1];
                double len = Math.Sqrt(dx * dx + dy * dy);
                if (len < 1e-6) continue;
                double ux = dx / len;
                double uy = dy / len;

                long gx = (long)Math.Floor(pt[0] / segCellSize);
                long gy = (long)Math.Floor(pt[1] / segCellSize);
                if (!segGrid.TryGetValue((gx, gy), out var candidates)) continue;

                double bestT = double.PositiveInfinity;
                double hitX = pt[0], hitY = pt[1];
                bool alreadyTouching = false;

                foreach (int j in candidates)
                {
                    if (i == j) continue;
                    var target = updated[j];
                    double qx = target.End[0] - target.Start[0];
                    double qy = target.End[1] - target.Start[1];
                    double qLen = Math.Sqrt(qx * qx + qy * qy);
                    if (qLen < 1e-6) continue;

                    double projS = Math.Clamp(((pt[0] - target.Start[0]) * qx + (pt[1] - target.Start[1]) * qy) / (qLen * qLen), 0.0, 1.0);
                    double nearX = target.Start[0] + projS * qx;
                    double nearY = target.Start[1] + projS * qy;
                    if ((pt[0] - nearX) * (pt[0] - nearX) + (pt[1] - nearY) * (pt[1] - nearY) <= 0.005 * 0.005)
                    {
                        alreadyTouching = true;
                        break;
                    }

                    double denom = ux * qy - uy * qx;
                    if (Math.Abs(denom) < 1e-6 * qLen) continue;

                    double rx = target.Start[0] - pt[0];
                    double ry = target.Start[1] - pt[1];
                    double t = (rx * qy - ry * qx) / denom;
                    double s = (rx * uy - ry * ux) / denom;
                    double sTol = rayMaxM / qLen;

                    if (t >= 0.002 && t <= rayMaxM && s >= -sTol && s <= 1.0 + sTol && t < bestT)
                    {
                        bestT = t;
                        hitX = pt[0] + t * ux;
                        hitY = pt[1] + t * uy;
                        if (s < 0.0)
                        {
                            target.Start[0] = hitX;
                            target.Start[1] = hitY;
                        }
                        else if (s > 1.0)
                        {
                            target.End[0] = hitX;
                            target.End[1] = hitY;
                        }
                    }
                }

                if (!alreadyTouching && bestT < double.PositiveInfinity)
                {
                    pt[0] = hitX;
                    pt[1] = hitY;
                }
            }
        }

        // Pass 3: Connect eccentric perimeter column tops (not already within 0.05m of a beam)
        // orthogonally to the nearest beam axis within 0.65m using a short rigid tie stub.
        if (columnCenters.Count > 0)
        {
            var eccentricTies = new List<RawLineElement>();
            foreach (var col in columnCenters)
            {
                long gx = (long)Math.Floor(col.X / segCellSize);
                long gy = (long)Math.Floor(col.Y / segCellSize);
                double bestDist = double.PositiveInfinity;
                double footX = col.X, footY = col.Y, footZ = 0.0;
                RawLineElement? hostBeam = null;

                for (long ix = gx - 1; ix <= gx + 1; ix++)
                {
                    for (long iy = gy - 1; iy <= gy + 1; iy++)
                    {
                        if (!segGrid.TryGetValue((ix, iy), out var list)) continue;
                        foreach (int j in list)
                        {
                            var target = updated[j];
                            double qx = target.End[0] - target.Start[0];
                            double qy = target.End[1] - target.Start[1];
                            double qLen2 = qx * qx + qy * qy;
                            if (qLen2 < 1e-8) continue;
                            double s = Math.Clamp(((col.X - target.Start[0]) * qx + (col.Y - target.Start[1]) * qy) / qLen2, 0.0, 1.0);
                            double fx = target.Start[0] + s * qx;
                            double fy = target.Start[1] + s * qy;
                            double dist = Math.Sqrt((col.X - fx) * (col.X - fx) + (col.Y - fy) * (col.Y - fy));
                            if (dist < bestDist)
                            {
                                bestDist = dist;
                                footX = fx;
                                footY = fy;
                                footZ = target.Start[2] + s * (target.End[2] - target.Start[2]);
                                hostBeam = target;
                            }
                        }
                    }
                }

                if (hostBeam != null && bestDist > 0.05 && bestDist <= 0.65)
                {
                    var tieText = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
                    {
                        ["str.role"] = "beam",
                        ["str.section"] = hostBeam.UserText.TryGetValue("str.section", out var sId) ? sId : "400x400",
                    };
                    if (hostBeam.UserText.TryGetValue("str.material", out var matId))
                    {
                        tieText["str.material"] = matId;
                    }
                    eccentricTies.Add(new RawLineElement(
                        new[] { col.X, col.Y, footZ },
                        new[] { footX, footY, footZ },
                        tieText,
                        hostBeam.LayerName));
                }
            }

            updated.AddRange(eccentricTies);
        }

        return updated;
    }

    internal static List<RawLineElement> BridgeCollinearBeamGaps(
        List<RawLineElement> beams,
        List<(double X, double Y)> columnCenters,
        double maxGapM,
        double maxAnchoredGapM)
    {
        var colGrid = CadAnnotationParser.BuildSpatialPointBucket(columnCenters, 1.0);

        const double crossCell = 2.0;
        var crossGrid = new Dictionary<(long, long), List<(double X0, double Y0, double X1, double Y1)>>();
        foreach (var b in beams)
        {
            long minX = (long)Math.Floor(Math.Min(b.Start[0], b.End[0]) / crossCell);
            long maxX = (long)Math.Floor(Math.Max(b.Start[0], b.End[0]) / crossCell);
            long minY = (long)Math.Floor(Math.Min(b.Start[1], b.End[1]) / crossCell);
            long maxY = (long)Math.Floor(Math.Max(b.Start[1], b.End[1]) / crossCell);
            for (long gx = minX; gx <= maxX; gx++)
            {
                for (long gy = minY; gy <= maxY; gy++)
                {
                    if (!crossGrid.TryGetValue((gx, gy), out var list))
                    {
                        list = new();
                        crossGrid[(gx, gy)] = list;
                    }
                    list.Add((b.Start[0], b.Start[1], b.End[0], b.End[1]));
                }
            }
        }

        bool HasAnchorInsideGap(double x0, double y0, double x1, double y1, double ux, double uy)
        {
            double mx = 0.5 * (x0 + x1);
            double my = 0.5 * (y0 + y1);
            double gapLen = Math.Sqrt((x1 - x0) * (x1 - x0) + (y1 - y0) * (y1 - y0));

            long cgx = (long)Math.Floor(mx / 1.0);
            long cgy = (long)Math.Floor(my / 1.0);
            for (long ix = cgx - 1; ix <= cgx + 1; ix++)
            {
                for (long iy = cgy - 1; iy <= cgy + 1; iy++)
                {
                    if (!colGrid.TryGetValue((ix, iy), out var cols)) continue;
                    foreach (var c in cols)
                    {
                        double proj = (c.X - x0) * ux + (c.Y - y0) * uy;
                        double perp = Math.Abs((c.X - x0) * (-uy) + (c.Y - y0) * ux);
                        if (proj >= -0.25 && proj <= gapLen + 0.25 && perp <= 0.60)
                        {
                            return true;
                        }
                    }
                }
            }

            long bgx = (long)Math.Floor(mx / crossCell);
            long bgy = (long)Math.Floor(my / crossCell);
            for (long ix = bgx - 1; ix <= bgx + 1; ix++)
            {
                for (long iy = bgy - 1; iy <= bgy + 1; iy++)
                {
                    if (!crossGrid.TryGetValue((ix, iy), out var segs)) continue;
                    foreach (var s in segs)
                    {
                        double sdx = s.X1 - s.X0, sdy = s.Y1 - s.Y0;
                        double sLen = Math.Sqrt(sdx * sdx + sdy * sdy);
                        if (sLen < 1e-6) continue;
                        double sux = sdx / sLen, suy = sdy / sLen;
                        if (Math.Abs(sux * ux + suy * uy) > 0.3) continue;
                        foreach (var endPt in new[] { (s.X0, s.Y0), (s.X1, s.Y1) })
                        {
                            double proj = (endPt.Item1 - x0) * ux + (endPt.Item2 - y0) * uy;
                            double perp = Math.Abs((endPt.Item1 - x0) * (-uy) + (endPt.Item2 - y0) * ux);
                            if (proj >= -0.25 && proj <= gapLen + 0.25 && perp <= 0.50)
                            {
                                return true;
                            }
                        }
                    }
                }
            }

            return false;
        }

        var buckets = new Dictionary<(int AngleKey, long VKey), List<(int OrigIdx, double Ux, double Uy, double Nx, double Ny, double U0, double U1, double V, double Z)>>();
        var consumed = new bool[beams.Count];
        var result = new List<RawLineElement>();

        for (int i = 0; i < beams.Count; i++)
        {
            var b = beams[i];
            double dx = b.End[0] - b.Start[0];
            double dy = b.End[1] - b.Start[1];
            double len = Math.Sqrt(dx * dx + dy * dy);
            if (len < 1e-6) continue;

            double ux = dx / len;
            double uy = dy / len;
            if (ux < -1e-6 || (Math.Abs(ux) <= 1e-6 && uy < 0))
            {
                ux = -ux;
                uy = -uy;
            }
            double nx = -uy;
            double ny = ux;
            double uA = b.Start[0] * ux + b.Start[1] * uy;
            double uB = b.End[0] * ux + b.End[1] * uy;
            double v = 0.5 * ((b.Start[0] * nx + b.Start[1] * ny) + (b.End[0] * nx + b.End[1] * ny));
            double z = 0.5 * (b.Start[2] + b.End[2]);

            double angDeg = Math.Atan2(uy, ux) * 180.0 / Math.PI;
            int angleKey = (int)Math.Round(angDeg / 1.0);
            long vKey = (long)Math.Round(v / 0.03);

            var key = (angleKey, vKey);
            if (!buckets.TryGetValue(key, out var list))
            {
                list = new();
                buckets[key] = list;
            }
            list.Add((i, ux, uy, nx, ny, Math.Min(uA, uB), Math.Max(uA, uB), v, z));
        }

        foreach (var kv in buckets)
        {
            var sorted = kv.Value.OrderBy(x => x.U0).ToList();
            int idx = 0;
            while (idx < sorted.Count)
            {
                var anchor = sorted[idx];
                double curU0 = anchor.U0;
                double curU1 = anchor.U1;
                double sumV = anchor.V;
                double sumZ = anchor.Z;
                int count = 1;
                int bestTemplateIdx = anchor.OrigIdx;
                double bestTemplateLen = anchor.U1 - anchor.U0;
                consumed[anchor.OrigIdx] = true;

                int next = idx + 1;
                while (next < sorted.Count)
                {
                    var cand = sorted[next];
                    double gap = cand.U0 - curU1;
                    bool sameLine = Math.Abs(cand.V - anchor.V) <= 0.03;
                    bool canBridge = sameLine && gap <= maxGapM;
                    if (!canBridge && sameLine && gap > maxGapM && gap <= maxAnchoredGapM)
                    {
                        double avgV = sumV / count;
                        double gx0 = curU1 * anchor.Ux + avgV * anchor.Nx;
                        double gy0 = curU1 * anchor.Uy + avgV * anchor.Ny;
                        double gx1 = cand.U0 * anchor.Ux + avgV * anchor.Nx;
                        double gy1 = cand.U0 * anchor.Uy + avgV * anchor.Ny;
                        canBridge = HasAnchorInsideGap(gx0, gy0, gx1, gy1, anchor.Ux, anchor.Uy);
                    }

                    if (canBridge)
                    {
                        curU1 = Math.Max(curU1, cand.U1);
                        sumV += cand.V;
                        sumZ += cand.Z;
                        count++;
                        double candLen = cand.U1 - cand.U0;
                        if (candLen > bestTemplateLen)
                        {
                            bestTemplateLen = candLen;
                            bestTemplateIdx = cand.OrigIdx;
                        }
                        consumed[cand.OrigIdx] = true;
                        next++;
                    }
                    else
                    {
                        break;
                    }
                }

                if (count == 1)
                {
                    result.Add(beams[anchor.OrigIdx]);
                }
                else
                {
                    double avgV = sumV / count;
                    double avgZ = sumZ / count;
                    var template = beams[bestTemplateIdx];
                    double[] p0 = { curU0 * anchor.Ux + avgV * anchor.Nx, curU0 * anchor.Uy + avgV * anchor.Ny, avgZ };
                    double[] p1 = { curU1 * anchor.Ux + avgV * anchor.Nx, curU1 * anchor.Uy + avgV * anchor.Ny, avgZ };
                    result.Add(new RawLineElement(
                        p0,
                        p1,
                        new Dictionary<string, string>(template.UserText, StringComparer.OrdinalIgnoreCase),
                        template.LayerName,
                        template.ObjectName));
                }
                idx = next;
            }
        }

        for (int i = 0; i < beams.Count; i++)
        {
            if (!consumed[i]) result.Add(beams[i]);
        }
        return result;
    }
}
