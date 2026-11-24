using StructAI.Core;
using Xunit;

namespace StructAI.Tests;

public class CrossLanguageTests
{
    [Fact]
    public void ThreeStorySampleMatchesCanonicalCountsAndLoads()
    {
        var model = SampleBuilder.CreateThreeStoryRcFrame();
        Assert.Empty(UsmValidator.Validate(model));
        Assert.Equal(36, model.Nodes.Count);
        Assert.Equal(63, model.Members.Count);
        Assert.Equal(12, model.Areas.Count);
        Assert.Equal(27, model.Members.Count(m => m.Role == "column"));
        Assert.Equal(36, model.Members.Count(m => m.Role == "beam"));
        Assert.Equal(9, model.Nodes.Count(n => n.Restraint.All(r => r)));
        Assert.Equal(9, model.Loads.Point.Count);
        Assert.Equal(24, model.Loads.Area.Count);
        Assert.Equal(7, model.Combinations.Count);
    }

    [Fact]
    public void ThreeStorySampleMatchesExpectedTotalAppliedLoads()
    {
        var model = SampleBuilder.CreateThreeStoryRcFrame();
        double totalWindX = model.Loads.Point
            .Where(p => p.Pattern == "WIND_X")
            .Sum(p => p.Forces[0]);
        Assert.Equal(180.0, totalWindX, precision: 9);

        // 12 slabs x (6 m x 6 m = 36 m^2) = 432 m^2 x 2.0 kN/m^2 = 864 kN
        double totalLiveAreaLoad = model.Loads.Area
            .Where(a => a.Pattern == "LIVE")
            .Sum(a => a.Value * 36.0);
        Assert.Equal(864.0, totalLiveAreaLoad, precision: 9);
    }

    [Fact]
    public void MemberGroupAndLocalAxesMatchGeometry()
    {
        var model = SampleBuilder.CreateThreeStoryRcFrame();
        var nodeMap = model.Nodes.ToDictionary(n => n.Id, n => n.Xyz);

        foreach (var m in model.Members)
        {
            var recomputed = LocalAxesCalculator.ComputeCsiAxes(nodeMap[m.INode], nodeMap[m.JNode], m.Beta);
            for (int i = 0; i < 3; i++)
            {
                Assert.Equal(recomputed.E1[i], m.LocalAxes.E1[i], precision: 12);
                Assert.Equal(recomputed.E2[i], m.LocalAxes.E2[i], precision: 12);
                Assert.Equal(recomputed.E3[i], m.LocalAxes.E3[i], precision: 12);
            }
        }
    }
}
