using System.Globalization;
using System.Text.RegularExpressions;
using StructAI.Core;

namespace StructAI.Cad;

internal static partial class CadAnnotationParser
{
    internal readonly record struct RecognizedSectionText(
        double[] Pos,
        string SectionId,
        double? WidthM,
        double? DepthM = null,
        string? MaterialId = null,
        string? CodeRoleHint = null);

    internal readonly record struct ScheduleSpec(
        string SectionId,
        double? WidthM,
        double? DepthM,
        string? MaterialId,
        string? RoleHint);

    internal static List<RecognizedSectionText> ExtractRecognizedSectionTexts(
        IReadOnlyList<CadTextRecord> texts,
        IReadOnlyList<CadLineRecord>? lines = null,
        CadConversionMapping? mapping = null)
    {
        var scheduleMap = ExtractSectionSchedule(texts, out var scheduleExclusions);

        if (mapping?.SectionAliases != null)
        {
            foreach (var kv in mapping.SectionAliases)
            {
                string rawVal = kv.Value?.Trim() ?? string.Empty;
                if (string.IsNullOrWhiteSpace(rawVal)) continue;
                string[] parts = rawVal.Split('|', 2, StringSplitOptions.TrimEntries);
                string secToken = parts[0];
                string? matHint = parts.Length > 1 && !string.IsNullOrWhiteSpace(parts[1]) ? parts[1] : null;
                if (SectionCatalog.TryParseSection(secToken, "TMP", out var sec) && sec != null)
                {
                    var (wM, dM) = ExtractSectionDimensionsM(sec);
                    scheduleMap[kv.Key.Trim()] = new ScheduleSpec(sec.Id, wM, dM, matHint, InferRoleHintFromCode(kv.Key));
                }
            }
        }

        // Build leader vertex graph for leader layers (e.g. column code labels with leader lines)
        var leaderAdj = new Dictionary<(long, long), List<double[]>>();
        if (lines != null && mapping != null)
        {
            static (long, long) QKey(double[] pt) => ((long)Math.Round(pt[0] * 50.0), (long)Math.Round(pt[1] * 50.0));
            foreach (var line in lines)
            {
                var rule = CadLayerResolver.ResolveLayerRule(line.Layer, mapping);
                if (rule?.IsLeader != true) continue;
                var k0 = QKey(line.Start);
                var k1 = QKey(line.End);
                if (!leaderAdj.TryGetValue(k0, out var l0)) { l0 = new(); leaderAdj[k0] = l0; }
                if (!leaderAdj.TryGetValue(k1, out var l1)) { l1 = new(); leaderAdj[k1] = l1; }
                l0.Add(line.End);
                l1.Add(line.Start);
            }
        }

        List<double[]> ResolveLabelPositions(double[] origin)
        {
            if (leaderAdj.Count == 0)
            {
                return new List<double[]> { origin };
            }

            static (long, long) QKey(double[] pt) => ((long)Math.Round(pt[0] * 50.0), (long)Math.Round(pt[1] * 50.0));
            long gx = (long)Math.Round(origin[0] * 50.0);
            long gy = (long)Math.Round(origin[1] * 50.0);
            var queue = new Queue<(long, long)>();
            var visited = new HashSet<(long, long)>();
            var leafTips = new List<(double DistSq, double[] Pt)>();

            for (long ix = gx - 18; ix <= gx + 18; ix++)
            {
                for (long iy = gy - 18; iy <= gy + 18; iy++)
                {
                    var key = (ix, iy);
                    if (leaderAdj.ContainsKey(key) && visited.Add(key))
                    {
                        queue.Enqueue(key);
                    }
                }
            }

            if (queue.Count == 0)
            {
                return new List<double[]> { origin };
            }

            while (queue.Count > 0)
            {
                var cur = queue.Dequeue();
                if (!leaderAdj.TryGetValue(cur, out var nbrs)) continue;
                if (nbrs.Count == 1)
                {
                    double px = cur.Item1 / 50.0;
                    double py = cur.Item2 / 50.0;
                    double ddx = px - origin[0];
                    double ddy = py - origin[1];
                    leafTips.Add((ddx * ddx + ddy * ddy, new[] { px, py, origin.Length > 2 ? origin[2] : 0.0 }));
                }
                foreach (var nxt in nbrs)
                {
                    var nk = QKey(nxt);
                    if (visited.Add(nk))
                    {
                        queue.Enqueue(nk);
                    }
                }
            }

            if (leafTips.Count == 0)
            {
                return new List<double[]> { origin };
            }

            var bestTip = leafTips.OrderByDescending(t => t.DistSq).First().Pt;
            return new List<double[]> { bestTip };
        }

        var list = new List<RecognizedSectionText>();
        foreach (CadTextRecord rec in texts)
        {
            if (IsInsideAnyBox(rec.Position, scheduleExclusions))
            {
                continue;
            }

            bool matchedCode = false;
            if (scheduleMap.Count > 0)
            {
                string[] codeTokens = rec.Text.Split(
                    new[] { ' ', '\t', '\r', '\n', '(', ')', '（', '）', ',', ';', '/' },
                    StringSplitOptions.RemoveEmptyEntries);
                foreach (string rawTok in codeTokens)
                {
                    string tok = rawTok.Trim();
                    if (scheduleMap.TryGetValue(tok, out var spec))
                    {
                        foreach (var anchorPos in ResolveLabelPositions(rec.Position))
                        {
                            list.Add(new RecognizedSectionText(
                                anchorPos,
                                spec.SectionId,
                                spec.WidthM,
                                spec.DepthM,
                                spec.MaterialId,
                                spec.RoleHint));
                        }
                        matchedCode = true;
                        break;
                    }
                }
            }

            if (matchedCode)
            {
                continue;
            }

            foreach (Match m in SectionTokenRegex().Matches(rec.Text))
            {
                string token = m.Value.Trim();
                if (SectionCatalog.TryParseSection(token, "TMP", out var sec) && sec != null)
                {
                    var (wM, dM) = ExtractSectionDimensionsM(sec);
                    string? matHint = InferMaterialTokenFromText(rec.Text);
                    foreach (var anchorPos in ResolveLabelPositions(rec.Position))
                    {
                        list.Add(new RecognizedSectionText(anchorPos, sec.Id, wM, dM, matHint, InferRoleHintFromCode(rec.Text)));
                    }
                    break;
                }
            }
        }
        return list;
    }

    internal static (double? WidthM, double? DepthM) ExtractSectionDimensionsM(UsmSection sec)
    {
        double? wM = null;
        if (sec.Dims.TryGetValue("b", out double b)) wM = b;
        else if (sec.Dims.TryGetValue("bf", out double bf)) wM = bf;
        else if (sec.Dims.TryGetValue("od", out double od)) wM = od;

        double? dM = null;
        if (sec.Dims.TryGetValue("h", out double h)) dM = h;
        else if (sec.Dims.TryGetValue("h_i", out double hi)) dM = hi;
        else if (sec.Dims.TryGetValue("od", out double od2)) dM = od2;

        return (wM, dM);
    }

    internal static string? InferRoleHintFromCode(string? text)
    {
        if (string.IsNullOrWhiteSpace(text)) return null;
        string trimmed = text.Trim().ToUpperInvariant();
        if (Regex.IsMatch(trimmed, @"^(?:GKZ|KZ|GZ|ZHZ|XZ|Z)\d"))
        {
            return "column";
        }
        if (Regex.IsMatch(trimmed, @"^(?:GKL|KL|WKL|JZL|GL|LL|XL|L)\d"))
        {
            return "beam";
        }
        return null;
    }

    internal static string? InferMaterialTokenFromText(string text)
    {
        var m = Regex.Match(text, @"\b(Q(?:235|355|390|420|460)[A-D]?|S(?:235|275|355|390|420|460)|C[2-6][05])\b", RegexOptions.IgnoreCase);
        return m.Success ? m.Groups[1].Value.ToUpperInvariant() : null;
    }

    internal static bool IsInsideAnyBox(double[] pt, List<(double MinX, double MinY, double MaxX, double MaxY)> boxes)
    {
        foreach (var (minX, minY, maxX, maxY) in boxes)
        {
            if (pt[0] >= minX && pt[0] <= maxX && pt[1] >= minY && pt[1] <= maxY)
            {
                return true;
            }
        }
        return false;
    }

    internal static Dictionary<string, ScheduleSpec> ExtractSectionSchedule(
        IReadOnlyList<CadTextRecord> texts,
        out List<(double MinX, double MinY, double MaxX, double MaxY)> scheduleBoxes)
    {
        var map = new Dictionary<string, ScheduleSpec>(StringComparer.OrdinalIgnoreCase);
        scheduleBoxes = new List<(double MinX, double MinY, double MaxX, double MaxY)>();
        if (texts.Count == 0) return map;

        // Detect Chinese structural section schedule table header rows (e.g. 构件编号 | 截面尺寸 | 材质)
        var codeHeaders = texts.Where(t =>
            t.Text.Contains("构件编号", StringComparison.OrdinalIgnoreCase)
            || t.Text.Contains("构件代号", StringComparison.OrdinalIgnoreCase)
            || t.Text.Trim().Equals("编号", StringComparison.OrdinalIgnoreCase)).ToList();

        foreach (var ch in codeHeaders)
        {
            double headerY = ch.Position[1];
            double codeX = ch.Position[0];

            var rowHdr = texts.Where(t => Math.Abs(t.Position[1] - headerY) <= 0.20).ToList();
            var secHdr = rowHdr.FirstOrDefault(t =>
                t.Text.Contains("截面", StringComparison.OrdinalIgnoreCase)
                || t.Text.Contains("规格", StringComparison.OrdinalIgnoreCase));
            if (secHdr == null) continue;

            var matHdr = rowHdr.FirstOrDefault(t =>
                t.Text.Contains("材质", StringComparison.OrdinalIgnoreCase)
                || t.Text.Contains("材料", StringComparison.OrdinalIgnoreCase)
                || t.Text.Contains("钢号", StringComparison.OrdinalIgnoreCase));

            double secX = secHdr.Position[0];
            double? matX = matHdr?.Position[0];
            double tableMinX = Math.Min(codeX, secX) - 1.0;
            double tableMaxX = (matX ?? secX) + 5.0;

            var candidateRows = texts
                .Where(t => t.Position[1] < headerY - 0.15
                    && t.Position[0] >= tableMinX
                    && t.Position[0] <= tableMaxX)
                .OrderByDescending(t => t.Position[1])
                .ToList();

            var yRows = new List<List<CadTextRecord>>();
            foreach (var item in candidateRows)
            {
                if (yRows.Count > 0 && Math.Abs(item.Position[1] - yRows[^1][0].Position[1]) <= 0.20)
                {
                    yRows[^1].Add(item);
                }
                else
                {
                    if (yRows.Count > 0 && (yRows[^1][0].Position[1] - item.Position[1]) > 2.2)
                    {
                        break; // Reached end of schedule table block
                    }
                    yRows.Add(new List<CadTextRecord> { item });
                }
            }

            double lowestRowY = headerY;
            int rowsMatched = 0;
            foreach (var row in yRows)
            {
                var codeCell = row.OrderBy(t => Math.Abs(t.Position[0] - codeX)).FirstOrDefault();
                var secCell = row.OrderBy(t => Math.Abs(t.Position[0] - secX)).FirstOrDefault();
                if (codeCell == null || secCell == null || ReferenceEquals(codeCell, secCell)) continue;
                if (Math.Abs(codeCell.Position[0] - codeX) > 1.5 || Math.Abs(secCell.Position[0] - secX) > 2.0) continue;

                string code = codeCell.Text.Trim();
                string rawSec = secCell.Text.Trim();
                if (string.IsNullOrWhiteSpace(code) || !SectionCatalog.TryParseSection(rawSec, "TMP", out var parsedSec) || parsedSec == null)
                {
                    continue;
                }

                string? matId = null;
                if (matX.HasValue)
                {
                    var matCell = row.OrderBy(t => Math.Abs(t.Position[0] - matX.Value)).FirstOrDefault();
                    if (matCell != null && Math.Abs(matCell.Position[0] - matX.Value) <= 1.5)
                    {
                        matId = InferMaterialTokenFromText(matCell.Text);
                    }
                }

                var (wM, dM) = ExtractSectionDimensionsM(parsedSec);
                map[code] = new ScheduleSpec(parsedSec.Id, wM, dM, matId, InferRoleHintFromCode(code));
                lowestRowY = Math.Min(lowestRowY, row.Min(r => r.Position[1]));
                rowsMatched++;
            }

            if (rowsMatched > 0)
            {
                scheduleBoxes.Add((tableMinX - 0.5, lowestRowY - 0.5, tableMaxX + 0.5, headerY + 2.0));
            }
        }

        return map;
    }

    internal static bool TryFindNearestSectionText(
        double[] target,
        List<RecognizedSectionText> sectionTexts,
        double maxRadiusM,
        out string? sectionId,
        double? preferredWidthM = null)
    {
        if (TryFindNearestSectionMatch(target, target, sectionTexts, maxRadiusM, out var m, preferredWidthM))
        {
            sectionId = m.SectionId;
            return true;
        }
        sectionId = null;
        return false;
    }

    internal static bool TryFindNearestSectionText(
        double[] segStart,
        double[] segEnd,
        List<RecognizedSectionText> sectionTexts,
        double maxRadiusM,
        out string? sectionId,
        double? preferredWidthM = null)
    {
        if (TryFindNearestSectionMatch(segStart, segEnd, sectionTexts, maxRadiusM, out var m, preferredWidthM))
        {
            sectionId = m.SectionId;
            return true;
        }
        sectionId = null;
        return false;
    }

    internal static bool TryFindNearestSectionMatch(
        double[] segStart,
        double[] segEnd,
        List<RecognizedSectionText> sectionTexts,
        double maxRadiusM,
        out RecognizedSectionText matched,
        double? preferredWidthM = null,
        double? preferredDepthM = null,
        string? targetRole = null)
    {
        matched = default;
        bool found = false;
        double bestScore = double.PositiveInfinity;
        double rSq = maxRadiusM * maxRadiusM;
        double qx = segEnd[0] - segStart[0];
        double qy = segEnd[1] - segStart[1];
        double qLenSq = qx * qx + qy * qy;

        foreach (var item in sectionTexts)
        {
            double distSq;
            double tParam = 0.5;
            if (qLenSq < 1e-12)
            {
                double dx = item.Pos[0] - segStart[0];
                double dy = item.Pos[1] - segStart[1];
                distSq = dx * dx + dy * dy;
            }
            else
            {
                tParam = Math.Clamp(((item.Pos[0] - segStart[0]) * qx + (item.Pos[1] - segStart[1]) * qy) / qLenSq, 0.0, 1.0);
                double nx = segStart[0] + tParam * qx;
                double ny = segStart[1] + tParam * qy;
                double dx = item.Pos[0] - nx;
                double dy = item.Pos[1] - ny;
                distSq = dx * dx + dy * dy;
            }

            if (distSq > rSq)
            {
                continue;
            }

            double penalty = 0.0;
            if (!string.IsNullOrEmpty(targetRole) && !string.IsNullOrEmpty(item.CodeRoleHint)
                && !string.Equals(targetRole, item.CodeRoleHint, StringComparison.OrdinalIgnoreCase))
            {
                penalty += 200.0;
            }
            if (qLenSq >= 1e-12 && (tParam < 0.04 || tParam > 0.96))
            {
                penalty += 0.05; // Prefer interior segment labels over perpendicular neighbor labels near endpoints
            }
            if (preferredWidthM.HasValue && item.WidthM.HasValue)
            {
                double dw = Math.Abs(item.WidthM.Value - preferredWidthM.Value);
                if (dw > 0.04)
                {
                    penalty += 100.0 + dw * 50.0;
                }
            }
            if (preferredDepthM.HasValue && item.DepthM.HasValue)
            {
                double dd = Math.Abs(item.DepthM.Value - preferredDepthM.Value);
                if (dd > 0.04)
                {
                    penalty += 100.0 + dd * 50.0;
                }
            }

            double score = distSq + penalty;
            if (score < bestScore)
            {
                bestScore = score;
                matched = item;
                found = true;
            }
        }
        return found;
    }

    internal static void AssignDoubleLineBeamSections(
        List<RawLineElement> beams,
        List<RecognizedSectionText> sectionTexts,
        bool matchNearestText,
        double textSearchRadiusM,
        ref int matchedTextSections)
    {
        var matchedByWidthMm = new Dictionary<int, Dictionary<string, int>>();
        var axisMatched = new Dictionary<(int AngleKey, long VKey, int WidthMm), List<(double MidU, string SecId)>>();

        static (int AngleKey, long VKey, double MidU) AxisInfo(RawLineElement b)
        {
            double dx = b.End[0] - b.Start[0];
            double dy = b.End[1] - b.Start[1];
            double len = Math.Sqrt(dx * dx + dy * dy);
            double ux = len > 1e-9 ? dx / len : 1.0;
            double uy = len > 1e-9 ? dy / len : 0.0;
            if (ux < -1e-6 || (Math.Abs(ux) <= 1e-6 && uy < 0))
            {
                ux = -ux;
                uy = -uy;
            }
            double nx = -uy, ny = ux;
            double v = 0.5 * ((b.Start[0] * nx + b.Start[1] * ny) + (b.End[0] * nx + b.End[1] * ny));
            double midU = 0.5 * ((b.Start[0] * ux + b.Start[1] * uy) + (b.End[0] * ux + b.End[1] * uy));
            int ang = (int)Math.Round(Math.Atan2(uy, ux) * 180.0 / Math.PI);
            return (ang, (long)Math.Round(v / 0.12), midU);
        }

        var widthsMm = new int[beams.Count];
        var matchedFlag = new bool[beams.Count];

        // 1. Direct closest point-to-segment text match
        for (int i = 0; i < beams.Count; i++)
        {
            var b = beams[i];
            double wM = b.UserText.TryGetValue("__cad_width_m", out var wStr)
                && double.TryParse(wStr, NumberStyles.Float, CultureInfo.InvariantCulture, out double parsedW)
                ? parsedW
                : 0.30;
            int bMm = Math.Max(100, (int)Math.Round(wM * 1000.0 / 10.0) * 10);
            widthsMm[i] = bMm;

            if (b.UserText.ContainsKey("str.section"))
            {
                matchedFlag[i] = true;
                continue;
            }

            if (matchNearestText
                && TryFindNearestSectionText(b.Start, b.End, sectionTexts, textSearchRadiusM, out string? secId, preferredWidthM: wM)
                && secId != null)
            {
                b.UserText["str.section"] = secId;
                matchedFlag[i] = true;
                matchedTextSections++;

                if (!matchedByWidthMm.TryGetValue(bMm, out var cntMap))
                {
                    cntMap = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
                    matchedByWidthMm[bMm] = cntMap;
                }
                cntMap[secId] = cntMap.GetValueOrDefault(secId) + 1;

                var (ang, vk, midU) = AxisInfo(b);
                var axKey = (ang, vk, bMm);
                if (!axisMatched.TryGetValue(axKey, out var axList))
                {
                    axList = new();
                    axisMatched[axKey] = axList;
                }
                axList.Add((midU, secId));
            }
        }

        // 2. For unmatched segments: inherit from same collinear axis + width first, then dominant same-width text section
        for (int i = 0; i < beams.Count; i++)
        {
            if (matchedFlag[i]) continue;
            var b = beams[i];
            int bMm = widthsMm[i];
            var (ang, vk, midU) = AxisInfo(b);

            string? inherited = null;
            double bestDu = double.PositiveInfinity;
            for (long dv = -1; dv <= 1; dv++)
            {
                if (!axisMatched.TryGetValue((ang, vk + dv, bMm), out var axList)) continue;
                foreach (var (u, sec) in axList)
                {
                    double du = Math.Abs(u - midU);
                    if (du < bestDu)
                    {
                        bestDu = du;
                        inherited = sec;
                    }
                }
            }

            if (inherited == null && matchedByWidthMm.TryGetValue(bMm, out var cntMap) && cntMap.Count > 0)
            {
                inherited = cntMap.OrderByDescending(kv => kv.Value).First().Key;
            }

            b.UserText["str.section"] = inherited ?? $"{bMm}x{Math.Max(400, bMm * 2)}";
        }
    }

    [GeneratedRegex(@"(?:TH\d+(?:-\d+)?[xX*]\d+(?:[xX*]\d+){2}|TB\d+[xX*]\d+-\d+|(?:H|HN|HM|HW|BOX|\u25A1|\u53E3|\u25A0|B|P|PIPE|C|CH|L)?\d+(?:[xX*]\d+){1,3})", RegexOptions.IgnoreCase)]
    private static partial Regex SectionTokenRegex();

    internal static string? FormatMemberRelease(bool[] relI, bool[] relJ)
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

    internal static Dictionary<(long, long), List<(double X, double Y)>> BuildSpatialPointBucket(
        List<(double X, double Y)> pts,
        double cellSize)
    {
        var grid = new Dictionary<(long, long), List<(double X, double Y)>>();
        foreach (var p in pts)
        {
            var key = ((long)Math.Floor(p.X / cellSize), (long)Math.Floor(p.Y / cellSize));
            if (!grid.TryGetValue(key, out var list))
            {
                list = new List<(double X, double Y)>();
                grid[key] = list;
            }
            list.Add(p);
        }
        return grid;
    }

    internal static void ApplyHingeMarkersIfNearby(
        double[] p0,
        double[] p1,
        Dictionary<(long, long), List<(double X, double Y)>> hingeGrid,
        Dictionary<string, string> userText)
    {
        if (hingeGrid.Count == 0 || userText.ContainsKey("str.release"))
        {
            return;
        }

        const double cellSize = 0.35;
        const double maxDistSq = 0.30 * 0.30;

        bool HasNearMarker(double[] pt)
        {
            long gx = (long)Math.Floor(pt[0] / cellSize);
            long gy = (long)Math.Floor(pt[1] / cellSize);
            for (long dx = -1; dx <= 1; dx++)
            {
                for (long dy = -1; dy <= 1; dy++)
                {
                    if (hingeGrid.TryGetValue((gx + dx, gy + dy), out var list))
                    {
                        foreach (var m in list)
                        {
                            double ddx = m.X - pt[0];
                            double ddy = m.Y - pt[1];
                            if (ddx * ddx + ddy * ddy <= maxDistSq)
                            {
                                return true;
                            }
                        }
                    }
                }
            }
            return false;
        }

        bool relI = HasNearMarker(p0);
        bool relJ = HasNearMarker(p1);
        if (!relI && !relJ)
        {
            return;
        }

        var parts = new List<string>();
        if (relI) parts.Add("i:000011");
        if (relJ) parts.Add("j:000011");
        userText["str.release"] = string.Join(';', parts);
    }
}
