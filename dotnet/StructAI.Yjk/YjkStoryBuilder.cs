using StructAI.Core;

namespace StructAI.Yjk;

internal sealed record YjkStory(
    int Id,
    int No,
    string Name,
    double BotM,
    double TopM,
    int FloorId = 0,
    int StdFlrNo = 0,
    bool IsBasement = false,
    bool IsCanonicalStdRep = true,
    int RepStoryId = 0)
{
    public int HeightMm => Math.Max(100, (int)Math.Round((TopM - BotM) * YjkExporter.ToMm));
    public double LevelBMm => Math.Round(BotM * YjkExporter.ToMm, 3);
}

internal static class YjkStoryBuilder
{
    internal static List<YjkStory> BuildStories(
        UsmModel model,
        Dictionary<string, UsmNode> nodeMap,
        YdbExportOptions options)
    {
        if (model.Stories.Count > 0)
        {
            var sorted = model.Stories
                .OrderBy(s => s.BottomZ)
                .ThenBy(s => s.No)
                .ToList();

            var explicitStories = new List<YjkStory>(sorted.Count);
            for (int i = 0; i < sorted.Count; i++)
            {
                UsmStory s = sorted[i];
                int no = s.No > 0 ? s.No : i + 1;
                string name = !string.IsNullOrWhiteSpace(s.Name) ? s.Name : $"{no}F";
                int stdFlrNo = s.StdFlrNo > 0 ? s.StdFlrNo : no;
                double topZ = s.TopZ > s.BottomZ + 1e-6 ? s.TopZ : s.BottomZ + options.DefaultStoryHeightM;
                explicitStories.Add(new YjkStory(
                    Id: no,
                    No: no,
                    Name: name,
                    BotM: s.BottomZ,
                    TopM: topZ,
                    FloorId: 0,
                    StdFlrNo: stdFlrNo,
                    IsBasement: s.IsBasement));
            }
            return explicitStories;
        }

        if (!UsmStructureClassifier.HasStoryConcept(model))
        {
            double zMin = model.Nodes.Count > 0 ? model.Nodes.Min(n => n.Xyz[2]) : 0.0;
            double zMax = model.Nodes.Count > 0 ? model.Nodes.Max(n => n.Xyz[2]) : zMin + options.DefaultStoryHeightM;
            double top = Math.Max(zMax, zMin + options.DefaultStoryHeightM);
            return new List<YjkStory> { new(1, 1, "1F", zMin, top, StdFlrNo: 1) };
        }

        double tol = Math.Max(0.01, options.ElevationToleranceM);
        var topCandidates = new List<double>();
        var botCandidates = new List<double>();

        foreach (var m in model.Members)
        {
            if (!nodeMap.TryGetValue(m.INode, out var ni) || !nodeMap.TryGetValue(m.JNode, out var nj)) continue;
            string role = (m.Role ?? string.Empty).Trim().ToLowerInvariant();
            double zMin = Math.Min(ni.Xyz[2], nj.Xyz[2]);
            double zMax = Math.Max(ni.Xyz[2], nj.Xyz[2]);

            if (role == "column" || zMax - zMin > 0.25)
            {
                topCandidates.Add(zMax);
                botCandidates.Add(zMin);
            }
            else
            {
                topCandidates.Add(0.5 * (zMin + zMax));
            }
        }

        foreach (var area in model.Areas)
        {
            var zs = area.NodeIds.Where(nodeMap.ContainsKey).Select(id => nodeMap[id].Xyz[2]).ToList();
            if (zs.Count == 0) continue;
            if (string.Equals(area.Type, "wall", StringComparison.OrdinalIgnoreCase))
            {
                topCandidates.Add(zs.Max());
                botCandidates.Add(zs.Min());
            }
            else
            {
                topCandidates.Add(zs.Average());
            }
        }

        if (topCandidates.Count == 0)
        {
            double z = model.Nodes.Count > 0 ? model.Nodes.Max(n => n.Xyz[2]) : 0.0;
            return new List<YjkStory> { new(1, 1, "1F", z - options.DefaultStoryHeightM, z, StdFlrNo: 1) };
        }

        static List<double> ClusterSorted(List<double> raw, double t)
        {
            var sorted = raw.OrderBy(v => v).ToList();
            var clusters = new List<(double Sum, int Cnt)> { (sorted[0], 1) };
            for (int i = 1; i < sorted.Count; i++)
            {
                double mean = clusters[^1].Sum / clusters[^1].Cnt;
                if (sorted[i] - mean <= t)
                {
                    clusters[^1] = (clusters[^1].Sum + sorted[i], clusters[^1].Cnt + 1);
                }
                else
                {
                    clusters.Add((sorted[i], 1));
                }
            }
            return clusters.Select(c => c.Sum / c.Cnt).ToList();
        }

        var topLevels = ClusterSorted(topCandidates, tol);
        double minBot = botCandidates.Count > 0 ? botCandidates.Min() : topLevels[0] - options.DefaultStoryHeightM;
        if (topLevels[0] - minBot < 0.25)
        {
            // All elements live near minBot (e.g. single ground truss or single-level plan)
            if (topLevels.Count == 1)
            {
                double top = topLevels[0];
                return new List<YjkStory> { new(1, 1, "1F", top - options.DefaultStoryHeightM, top, StdFlrNo: 1) };
            }
            topLevels.RemoveAt(0);
        }

        var stories = new List<YjkStory>();
        double prevTop = minBot;
        for (int i = 0; i < topLevels.Count; i++)
        {
            double top = topLevels[i];
            if (top - prevTop < 0.25) continue;
            int no = stories.Count + 1;
            stories.Add(new YjkStory(no, no, $"{no}F", prevTop, top, StdFlrNo: no));
            prevTop = top;
        }

        if (stories.Count == 0)
        {
            double top = topCandidates.Max();
            stories.Add(new YjkStory(1, 1, "1F", top - options.DefaultStoryHeightM, top, StdFlrNo: 1));
        }

        return stories;
    }

    internal static YjkStory MatchStoryByTopZ(List<YjkStory> stories, double topZ)
    {
        return stories.OrderBy(s => Math.Abs(s.TopM - topZ)).First();
    }
}
