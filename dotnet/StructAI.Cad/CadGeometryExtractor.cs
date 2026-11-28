using StructAI.Core;

namespace StructAI.Cad;

internal static class CadGeometryExtractor
{
    internal readonly record struct DoubleBeamCenterline(
        double[] Start,
        double[] End,
        double WidthM,
        string Layer,
        CadLayerRule? Rule);

    internal readonly record struct ProjectedEdge(
        int Index,
        double Ux,
        double Uy,
        double Nx,
        double Ny,
        double U0,
        double U1,
        double V,
        double Z,
        string Layer,
        CadLayerRule? Rule)
    {
        public double Length => U1 - U0;
    }

    internal static List<DoubleBeamCenterline> ExtractDoubleLineBeamCenterlines(
        List<(CadLineRecord Line, CadLayerRule? Rule)> edges,
        double defaultElevation)
    {
        const double minWidthM = 0.12;
        const double maxWidthM = 0.85;
        var buckets = new Dictionary<int, List<ProjectedEdge>>();

        for (int i = 0; i < edges.Count; i++)
        {
            var (line, rule) = edges[i];
            double dx = line.End[0] - line.Start[0];
            double dy = line.End[1] - line.Start[1];
            double len = Math.Sqrt(dx * dx + dy * dy);
            if (len < 0.08)
            {
                continue;
            }

            double ux = dx / len;
            double uy = dy / len;
            if (ux < -1e-6 || (Math.Abs(ux) <= 1e-6 && uy < 0))
            {
                ux = -ux;
                uy = -uy;
            }
            double nx = -uy;
            double ny = ux;

            double uA = line.Start[0] * ux + line.Start[1] * uy;
            double uB = line.End[0] * ux + line.End[1] * uy;
            double v = 0.5 * ((line.Start[0] * nx + line.Start[1] * ny) + (line.End[0] * nx + line.End[1] * ny));
            double z = 0.5 * (CadLayerResolver.OffsetZIfFlat(line.Start, rule?.ElevationM ?? defaultElevation)[2]
                + CadLayerResolver.OffsetZIfFlat(line.End, rule?.ElevationM ?? defaultElevation)[2]);

            double angDeg = Math.Atan2(uy, ux) * 180.0 / Math.PI;
            int angleKey = (int)Math.Round(angDeg / 2.0);
            if (!buckets.TryGetValue(angleKey, out var list))
            {
                list = new List<ProjectedEdge>();
                buckets[angleKey] = list;
            }

            list.Add(new ProjectedEdge(
                i, ux, uy, nx, ny,
                Math.Min(uA, uB), Math.Max(uA, uB), v, z,
                line.Layer, rule));
        }

        var result = new List<DoubleBeamCenterline>();
        var emittedKeys = new HashSet<(int, long, long, long)>();

        foreach (var kv in buckets)
        {
            int angleKey = kv.Key;
            var sorted = kv.Value.OrderBy(e => e.V).ToList();

            for (int i = 0; i < sorted.Count; i++)
            {
                var a = sorted[i];
                var bestMatches = new List<(ProjectedEdge B, double Dv, double Ov0, double Ov1)>();
                double bestDv = double.PositiveInfinity;

                for (int j = 0; j < sorted.Count; j++)
                {
                    if (i == j)
                    {
                        continue;
                    }
                    var b = sorted[j];
                    double dv = Math.Abs(b.V - a.V);
                    if (dv < minWidthM || dv > maxWidthM)
                    {
                        continue;
                    }

                    double ov0 = Math.Max(a.U0, b.U0);
                    double ov1 = Math.Min(a.U1, b.U1);
                    double ovLen = ov1 - ov0;
                    if (ovLen < 0.35)
                    {
                        continue;
                    }

                    if (dv < bestDv - 0.015)
                    {
                        bestDv = dv;
                        bestMatches.Clear();
                        bestMatches.Add((b, dv, ov0, ov1));
                    }
                    else if (Math.Abs(dv - bestDv) <= 0.015)
                    {
                        bestMatches.Add((b, dv, ov0, ov1));
                    }
                }

                foreach (var (b, dv, ov0, ov1) in bestMatches)
                {
                    double midV = 0.5 * (a.V + b.V);
                    var dedupKey = (angleKey, (long)Math.Round(midV * 100.0), (long)Math.Round(ov0 * 100.0), (long)Math.Round(ov1 * 100.0));
                    if (!emittedKeys.Add(dedupKey))
                    {
                        continue;
                    }

                    double midZ = 0.5 * (a.Z + b.Z);
                    double[] p0 = { ov0 * a.Ux + midV * a.Nx, ov0 * a.Uy + midV * a.Ny, midZ };
                    double[] p1 = { ov1 * a.Ux + midV * a.Nx, ov1 * a.Uy + midV * a.Ny, midZ };
                    CadLayerRule? pickedRule = a.Rule ?? b.Rule;
                    result.Add(new DoubleBeamCenterline(p0, p1, dv, a.Layer, pickedRule));
                }
            }
        }

        return result;
    }

    internal static int ExtractColumnsFromLooseOutlineLines(
        List<(CadLineRecord Line, CadLayerRule? Rule)> items,
        List<(double X, double Y)> existingCentroids,
        double defaultElevation,
        double defaultStoryHeight,
        List<RawLineElement> rawLines)
    {
        var parent = Enumerable.Range(0, items.Count).ToArray();
        int Find(int x)
        {
            while (parent[x] != x)
            {
                parent[x] = parent[parent[x]];
                x = parent[x];
            }
            return x;
        }
        void Union(int a, int b)
        {
            int ra = Find(a), rb = Find(b);
            if (ra != rb) parent[rb] = ra;
        }

        const double snapTol = 0.005; // 5 mm
        var gridBuckets = new Dictionary<(long, long), List<int>>();
        void RegisterPt(double x, double y, int idx)
        {
            long gx = (long)Math.Round(x / snapTol);
            long gy = (long)Math.Round(y / snapTol);
            for (long dx = -1; dx <= 1; dx++)
            {
                for (long dy = -1; dy <= 1; dy++)
                {
                    if (gridBuckets.TryGetValue((gx + dx, gy + dy), out var list))
                    {
                        foreach (int other in list)
                        {
                            Union(idx, other);
                        }
                    }
                }
            }
            var cell = (gx, gy);
            if (!gridBuckets.TryGetValue(cell, out var bucket))
            {
                bucket = new List<int>();
                gridBuckets[cell] = bucket;
            }
            bucket.Add(idx);
        }

        for (int i = 0; i < items.Count; i++)
        {
            var l = items[i].Line;
            RegisterPt(l.Start[0], l.Start[1], i);
            RegisterPt(l.End[0], l.End[1], i);
        }

        var groups = new Dictionary<int, List<(CadLineRecord Line, CadLayerRule? Rule)>>();
        for (int i = 0; i < items.Count; i++)
        {
            int root = Find(i);
            if (!groups.TryGetValue(root, out var g))
            {
                g = new List<(CadLineRecord, CadLayerRule?)>();
                groups[root] = g;
            }
            g.Add(items[i]);
        }

        int added = 0;
        foreach (var group in groups.Values)
        {
            double minX = double.PositiveInfinity, maxX = double.NegativeInfinity;
            double minY = double.PositiveInfinity, maxY = double.NegativeInfinity;
            double sumZ = 0;
            int zCnt = 0;

            foreach (var (l, _) in group)
            {
                foreach (var pt in new[] { l.Start, l.End })
                {
                    minX = Math.Min(minX, pt[0]);
                    maxX = Math.Max(maxX, pt[0]);
                    minY = Math.Min(minY, pt[1]);
                    maxY = Math.Max(maxY, pt[1]);
                    sumZ += pt[2];
                    zCnt++;
                }
            }

            double w = maxX - minX;
            double d = maxY - minY;
            if (w < 0.15 || d < 0.15 || w > 3.5 || d > 3.5)
            {
                continue;
            }

            double cx = 0.5 * (minX + maxX);
            double cy = 0.5 * (minY + maxY);
            if (existingCentroids.Any(c => (c.X - cx) * (c.X - cx) + (c.Y - cy) * (c.Y - cy) <= 0.05 * 0.05))
            {
                continue;
            }

            var primary = group[0];
            var rule = group.Select(x => x.Rule).FirstOrDefault(r => r != null);
            double zTop = rule?.ElevationM ?? defaultElevation;
            double colHeight = rule?.ColumnHeightM ?? defaultStoryHeight;
            if (colHeight <= 1.0e-3)
            {
                continue;
            }

            double avgZ = zCnt > 0 ? sumZ / zCnt : 0.0;
            double topZ = Math.Abs(avgZ) < 1e-9 ? zTop : avgZ;
            double botZ = topZ - colHeight;

            var userText = CadLayerResolver.BuildBaseUserText(rule, out _);
            userText["str.role"] = "column";

            if (!userText.ContainsKey("str.section"))
            {
                int bMm = Math.Max(50, (int)Math.Round(w * 1000.0 / 10.0) * 10);
                int hMm = Math.Max(50, (int)Math.Round(d * 1000.0 / 10.0) * 10);
                userText["str.section"] = $"{bMm}x{hMm}";
            }

            rawLines.Add(new RawLineElement(
                new[] { cx, cy, botZ },
                new[] { cx, cy, topZ },
                userText,
                primary.Line.Layer));
            existingCentroids.Add((cx, cy));
            added++;
        }

        return added;
    }
}
