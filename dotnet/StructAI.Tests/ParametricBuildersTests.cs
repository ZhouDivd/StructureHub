using StructAI.Core;
using Xunit;

namespace StructAI.Tests;

public class ParametricBuildersTests
{
    [Fact]
    public void BuildFrameRaw_DefaultSpec_ProducesExpectedCountsAndMetadata()
    {
        var raw = ParametricBuilders.BuildFrameRaw(new ParametricFrameSpec());

        // Default: CountX=2, CountY=2, Stories=3
        // Columns: 3 * 3 * 3 = 27
        // BeamsX: 3 * 3 * 2 = 18
        // BeamsY: 3 * 3 * 2 = 18
        // Total lines = 63
        Assert.Equal(63, raw.Lines.Count);
        Assert.Equal(12, raw.Areas.Count); // 3 * 2 * 2
        // Base supports (3*3=9) + WindX nodes at X=0 (3*3=9) = 18
        Assert.Equal(18, raw.Points.Count);
        Assert.Equal("Parametric_Frame", raw.DocumentMetadata["str.project"]);
        Assert.Equal("true", raw.DocumentMetadata["str.units_already_meters"]);
        Assert.Equal("wind:0.0", raw.DocumentMetadata["str.pattern.WIND_X"]);
    }

    [Fact]
    public void BuildFrameRaw_FiveStories_ProducesAccurateCountsAndElevations()
    {
        var spec = new ParametricFrameSpec
        {
            ProjectName = "Frame_5S",
            BayX = 5.0,
            BayY = 7.0,
            CountX = 3,
            CountY = 2,
            Stories = 5,
            StoryHeight = 3.2,
            SlabThickness = 0.15,
            Material = "C35",
            WindXNodeLoad = 15.0,
        };

        var raw = ParametricBuilders.BuildFrameRaw(spec);

        int cols = 5 * 4 * 3; // 60
        int beamsX = 5 * 3 * 3; // 45
        int beamsY = 5 * 4 * 2; // 40
        Assert.Equal(cols + beamsX + beamsY, raw.Lines.Count);
        Assert.Equal(5 * 3 * 2, raw.Areas.Count);
        int baseSupports = 4 * 3;
        int windNodes = 5 * 3;
        Assert.Equal(baseSupports + windNodes, raw.Points.Count);

        double maxZ = raw.Lines.SelectMany(l => new[] { l.Start[2], l.End[2] }).Max();
        Assert.Equal(16.0, maxZ, precision: 6);
        Assert.All(raw.Areas, a => Assert.Equal("SLAB_150", a.UserText["str.section"]));
    }

    [Fact]
    public void BuildFrameRaw_ZeroWind_OmitsWindPatternAndWindNodeLoads()
    {
        var spec = new ParametricFrameSpec
        {
            CountX = 2,
            CountY = 2,
            Stories = 3,
            WindXNodeLoad = 0.0,
        };

        var raw = ParametricBuilders.BuildFrameRaw(spec);

        Assert.Equal(9, raw.Points.Count);
        Assert.False(raw.DocumentMetadata.ContainsKey("str.pattern.WIND_X"));
        Assert.DoesNotContain(raw.Points, p => p.UserText.ContainsKey("str.load.WIND_X"));
    }

    [Theory]
    [InlineData(0, 2, 3, 6.0, 6.0, 3.6, 0.12)]
    [InlineData(2, 0, 3, 6.0, 6.0, 3.6, 0.12)]
    [InlineData(2, 2, 0, 6.0, 6.0, 3.6, 0.12)]
    [InlineData(2, 2, 3, 0.0, 6.0, 3.6, 0.12)]
    [InlineData(2, 2, 3, 6.0, -1.0, 3.6, 0.12)]
    [InlineData(2, 2, 3, 6.0, 6.0, 0.0, 0.12)]
    [InlineData(2, 2, 3, 6.0, 6.0, 3.6, 0.0)]
    public void BuildFrameRaw_InvalidDimensionsOrCounts_ThrowArgumentOutOfRange(
        int cx, int cy, int stories, double bx, double by, double h, double t)
    {
        var spec = new ParametricFrameSpec
        {
            CountX = cx,
            CountY = cy,
            Stories = stories,
            BayX = bx,
            BayY = by,
            StoryHeight = h,
            SlabThickness = t,
        };

        Assert.Throws<ArgumentOutOfRangeException>(() => ParametricBuilders.BuildFrameRaw(spec));
    }

    [Fact]
    public void BuildFrameRaw_NullSpec_ThrowsArgumentNullException()
    {
        Assert.Throws<ArgumentNullException>(() => ParametricBuilders.BuildFrameRaw(null!));
    }

    [Fact]
    public void BuildFrameRaw_TopologyBuilderAndValidator_PassForFiveStoryFrame()
    {
        var raw = ParametricBuilders.BuildFrameRaw(new ParametricFrameSpec
        {
            ProjectName = "Valid_5Story_Frame",
            Stories = 5,
            CountX = 2,
            CountY = 2,
        });

        var result = TopologyBuilder.Build(
            raw.Lines,
            raw.Areas,
            raw.Points,
            new TopologyBuildOptions
            {
                ProjectName = "Rhino_Model",
                UnitScaleToMeters = 1.0,
                AutoGenerateGb50009Combos = true,
                DocumentMetadata = raw.DocumentMetadata,
            });

        UsmValidator.AssertValid(result.Model);
        Assert.Equal("Valid_5Story_Frame", result.Model.Meta.Project);
        Assert.Equal(54, result.Model.Nodes.Count); // 6 levels * 3 * 3
        Assert.Equal(105, result.Model.Members.Count); // 5*(9 cols + 6 bx + 6 by)
        Assert.Equal(20, result.Model.Areas.Count);
        Assert.Equal(3, result.Model.LoadPatterns.Count);
        Assert.True(result.Model.Combinations.Count > 0);
        Assert.Empty(result.Diagnostics.HangingNodeIds);
    }

    [Fact]
    public void BuildFrameRaw_ZeroWind_TopologyBuilderAndValidator_PassWithoutWindPattern()
    {
        var raw = ParametricBuilders.BuildFrameRaw(new ParametricFrameSpec
        {
            ProjectName = "Gravity_Only_Frame",
            WindXNodeLoad = 0.0,
        });

        var result = TopologyBuilder.Build(
            raw.Lines,
            raw.Areas,
            raw.Points,
            new TopologyBuildOptions
            {
                ProjectName = "Rhino_Model",
                AutoGenerateGb50009Combos = true,
                DocumentMetadata = raw.DocumentMetadata,
            });

        UsmValidator.AssertValid(result.Model);
        Assert.DoesNotContain(result.Model.LoadPatterns, p => p.Id == "WIND_X");
        Assert.Equal(2, result.Model.LoadPatterns.Count);
    }

    [Fact]
    public void BuildGridRaw_DefaultSpec_ProducesExpectedCountsReleasesAndMetadata()
    {
        var raw = ParametricBuilders.BuildGridRaw(new ParametricGridSpec());

        // Nx=10, Ny=10
        // TopX: 11 * 10 = 110
        // TopY: 11 * 10 = 110
        // BotX: 10 * 9 = 90
        // BotY: 10 * 9 = 90
        // Web: 10 * 10 * 4 = 400
        // Total = 800
        Assert.Equal(800, raw.Lines.Count);
        Assert.Empty(raw.Areas);
        Assert.Equal(121, raw.Points.Count); // 11 * 11 top chord points
        Assert.All(raw.Lines, l => Assert.Equal("i:M2M3;j:M2M3", l.UserText["str.release"]));
        Assert.Equal("true", raw.DocumentMetadata["str.units_already_meters"]);
    }

    [Theory]
    [InlineData(1.2)]
    [InlineData(1.8)]
    public void BuildGridRaw_VariedDepth_SetsExactTopChordElevationAndTopologyPasses(double depth)
    {
        var raw = ParametricBuilders.BuildGridRaw(new ParametricGridSpec
        {
            ProjectName = $"Grid_D_{depth}",
            SpanX = 24.0,
            SpanY = 24.0,
            Nx = 6,
            Ny = 8,
            Depth = depth,
        });

        double maxZ = raw.Points.Max(p => p.Point[2]);
        Assert.Equal(depth, maxZ, precision: 6);

        var result = TopologyBuilder.Build(
            raw.Lines,
            raw.Areas,
            raw.Points,
            new TopologyBuildOptions
            {
                ProjectName = "Rhino_Model",
                AutoGenerateGb50009Combos = true,
                DocumentMetadata = raw.DocumentMetadata,
            });

        UsmValidator.AssertValid(result.Model);
        // Top nodes: 7 * 9 = 63; Bottom nodes: 6 * 8 = 48 => 111
        Assert.Equal(111, result.Model.Nodes.Count);
        // TopX: 9*6=54, TopY: 7*8=56, BotX: 8*5=40, BotY: 6*7=42, Web: 6*8*4=192 => 384
        Assert.Equal(384, result.Model.Members.Count);
        Assert.Equal(28, result.Model.Nodes.Count(n => n.Restraint.Any(r => r)));
        Assert.Empty(result.Diagnostics.HangingNodeIds);
    }

    [Fact]
    public void BuildGridRaw_Nx6Ny8_ProducesExactCounts()
    {
        var raw = ParametricBuilders.BuildGridRaw(new ParametricGridSpec
        {
            Nx = 6,
            Ny = 8,
            Depth = 1.2,
        });

        Assert.Equal(384, raw.Lines.Count);
        Assert.Equal(63, raw.Points.Count);
        Assert.Equal(28, raw.Points.Count(p => p.UserText["str.role"] == "support"));
        Assert.Equal(35, raw.Points.Count(p => p.UserText["str.role"] == "node_load"));
    }

    [Theory]
    [InlineData(1, 10, 20.0, 20.0, 1.5)]
    [InlineData(10, 1, 20.0, 20.0, 1.5)]
    [InlineData(10, 10, 0.0, 20.0, 1.5)]
    [InlineData(10, 10, 20.0, -5.0, 1.5)]
    [InlineData(10, 10, 20.0, 20.0, 0.0)]
    public void BuildGridRaw_InvalidSpecs_ThrowArgumentOutOfRange(
        int nx, int ny, double spanX, double spanY, double depth)
    {
        var spec = new ParametricGridSpec
        {
            Nx = nx,
            Ny = ny,
            SpanX = spanX,
            SpanY = spanY,
            Depth = depth,
        };

        Assert.Throws<ArgumentOutOfRangeException>(() => ParametricBuilders.BuildGridRaw(spec));
    }

    [Fact]
    public void BuildGridRaw_NullSpec_ThrowsArgumentNullException()
    {
        Assert.Throws<ArgumentNullException>(() => ParametricBuilders.BuildGridRaw(null!));
    }

    [Fact]
    public void ApplyMultiLoadString_ParsesMultiplePatternsAndSkipsMalformedEntries()
    {
        var ut = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);

        ParametricBuilders.ApplyMultiLoadString(ut, "DEAD:12@gravity; LIVE : 5.5@gravity ; malformed ; :bad; WIND_X: 10,0,0,0,0,0 ;");

        Assert.Equal(3, ut.Count);
        Assert.Equal("12@gravity", ut["str.load.DEAD"]);
        Assert.Equal("5.5@gravity", ut["str.load.LIVE"]);
        Assert.Equal("10,0,0,0,0,0", ut["str.load.WIND_X"]);
    }

    [Fact]
    public void ApplyMultiLoadString_NullOrEmptySpec_LeavesUserTextUntouched_AndNullTargetThrows()
    {
        var ut = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            ["str.role"] = "beam",
        };

        ParametricBuilders.ApplyMultiLoadString(ut, null);
        ParametricBuilders.ApplyMultiLoadString(ut, "   ");

        Assert.Single(ut);
        Assert.Equal("beam", ut["str.role"]);
        Assert.Throws<ArgumentNullException>(() => ParametricBuilders.ApplyMultiLoadString(null!, "DEAD:1.0"));
    }
}
