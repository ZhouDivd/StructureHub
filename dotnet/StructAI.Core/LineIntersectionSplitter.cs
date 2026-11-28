namespace StructAI.Core;

internal static class LineIntersectionSplitter
{
    internal static List<RawLineElement> SplitIntersectingLines(
        List<RawLineElement> lines,
        double tol,
        double minLen)
    {
        var splitParams = lines.Select(_ => new List<double> { 0.0, 1.0 }).ToArray();

        for (int i = 0; i < lines.Count; i++)
        {
            double lenA = Distance3D(lines[i].Start, lines[i].End);
            if (lenA < minLen)
            {
                continue;
            }
            for (int j = i + 1; j < lines.Count; j++)
            {
                double lenB = Distance3D(lines[j].Start, lines[j].End);
                if (lenB < minLen)
                {
                    continue;
                }

                if (TrySegmentIntersection(lines[i].Start, lines[i].End, lines[j].Start, lines[j].End, tol, out double s, out double t))
                {
                    double dsTol = tol / lenA;
                    double dtTol = tol / lenB;
                    if (s > dsTol && s < 1.0 - dsTol)
                    {
                        splitParams[i].Add(s);
                    }
                    if (t > dtTol && t < 1.0 - dtTol)
                    {
                        splitParams[j].Add(t);
                    }
                }
            }
        }

        var result = new List<RawLineElement>();
        for (int i = 0; i < lines.Count; i++)
        {
            var line = lines[i];
            double len = Distance3D(line.Start, line.End);
            var sorted = splitParams[i].OrderBy(v => v).ToList();
            var dedup = new List<double> { 0.0 };
            double minParamDelta = Math.Max(tol / Math.Max(len, minLen), 1.0e-6);

            foreach (double val in sorted)
            {
                if (val - dedup[^1] > minParamDelta && 1.0 - val > minParamDelta)
                {
                    dedup.Add(val);
                }
            }
            dedup.Add(1.0);

            if (dedup.Count == 2)
            {
                result.Add(line);
                continue;
            }

            line.UserText.TryGetValue("str.id", out string? baseId);
            line.UserText.TryGetValue("str.release", out string? rawRel);
            var (relI, relJ) = UserTextParser.ParseRelease(rawRel);

            for (int k = 0; k < dedup.Count - 1; k++)
            {
                double t0 = dedup[k];
                double t1 = dedup[k + 1];
                double[] p0 = Lerp(line.Start, line.End, t0);
                double[] p1 = Lerp(line.Start, line.End, t1);
                var subUt = new Dictionary<string, string>(line.UserText, StringComparer.OrdinalIgnoreCase);

                if (!string.IsNullOrWhiteSpace(baseId))
                {
                    subUt["str.id"] = $"{baseId}_{k + 1}";
                }
                if (subUt.ContainsKey("str.release"))
                {
                    subUt.Remove("str.release");
                    string? segRel = FormatSubsegmentRelease(
                        k == 0 ? relI : new bool[6],
                        k == dedup.Count - 2 ? relJ : new bool[6]);
                    if (!string.IsNullOrEmpty(segRel))
                    {
                        subUt["str.release"] = segRel;
                    }
                }

                result.Add(new RawLineElement(p0, p1, subUt, line.LayerName, line.ObjectName));
            }
        }

        return result;
    }

    internal static double Distance3D(double[] a, double[] b)
    {
        double dx = b[0] - a[0];
        double dy = b[1] - a[1];
        double dz = b[2] - a[2];
        return Math.Sqrt(dx * dx + dy * dy + dz * dz);
    }

    private static string? FormatSubsegmentRelease(bool[] relI, bool[] relJ)
    {
        var parts = new List<string>();
        if (relI.Any(b => b))
        {
            parts.Add("i:" + string.Concat(relI.Select(b => b ? '1' : '0')));
        }
        if (relJ.Any(b => b))
        {
            parts.Add("j:" + string.Concat(relJ.Select(b => b ? '1' : '0')));
        }
        return parts.Count > 0 ? string.Join(';', parts) : null;
    }

    private static bool TrySegmentIntersection(
        double[] p1, double[] q1,
        double[] p2, double[] q2,
        double tol,
        out double s,
        out double t)
    {
        double d1x = q1[0] - p1[0], d1y = q1[1] - p1[1], d1z = q1[2] - p1[2];
        double d2x = q2[0] - p2[0], d2y = q2[1] - p2[1], d2z = q2[2] - p2[2];
        double rx = p1[0] - p2[0], ry = p1[1] - p2[1], rz = p1[2] - p2[2];

        double a = d1x * d1x + d1y * d1y + d1z * d1z;
        double e = d2x * d2x + d2y * d2y + d2z * d2z;
        double f = d2x * rx + d2y * ry + d2z * rz;

        if (a <= 1e-18 || e <= 1e-18)
        {
            s = 0.0;
            t = 0.0;
            return false;
        }

        double c = d1x * rx + d1y * ry + d1z * rz;
        double b = d1x * d2x + d1y * d2y + d1z * d2z;
        double denom = a * e - b * b;

        if (Math.Abs(denom) < 1e-12 * a * e)
        {
            // Parallel segments: do not invent arbitrary split points unless endpoint touches interior (handled separately if needed)
            s = 0.0;
            t = 0.0;
            return false;
        }

        s = Math.Clamp((b * f - c * e) / denom, 0.0, 1.0);
        t = (b * s + f) / e;
        if (t < 0.0)
        {
            t = 0.0;
            s = Math.Clamp(-c / a, 0.0, 1.0);
        }
        else if (t > 1.0)
        {
            t = 1.0;
            s = Math.Clamp((b - c) / a, 0.0, 1.0);
        }

        double cx = p1[0] + s * d1x - (p2[0] + t * d2x);
        double cy = p1[1] + s * d1y - (p2[1] + t * d2y);
        double cz = p1[2] + s * d1z - (p2[2] + t * d2z);
        double distSq = cx * cx + cy * cy + cz * cz;
        return distSq <= tol * tol;
    }

    private static double[] Lerp(double[] a, double[] b, double t)
        => new[] { a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t };
}
