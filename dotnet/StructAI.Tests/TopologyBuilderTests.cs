using StructAI.Core;
using Xunit;

namespace StructAI.Tests;

public class TopologyBuilderTests
{
    [Fact]
    public void NodeMerging_MergesWithinOneMillimeterAndKeepsSeparateAtFiveMillimeters()
    {
        var mergedLines = new[]
        {
            new RawLineElement(
                new[] { 0.0, 0.0, 0.0 },
                new[] { 0.0, 0.0, 3.6 },
                new Dictionary<string, string> { ["str.role"] = "column" },
                "Columns"),
            new RawLineElement(
                new[] { 0.0005, 0.0, 3.6 },
                new[] { 6.0, 0.0, 3.6 },
                new Dictionary<string, string> { ["str.role"] = "beam" },
                "Beams"),
        };

        var mergedResult = TopologyBuilder.Build(
            mergedLines,
            Array.Empty<RawAreaElement>(),
            Array.Empty<RawPointElement>(),
            new TopologyBuildOptions { NodeMergeToleranceM = 1.0e-3 });

        Assert.Equal(3, mergedResult.Model.Nodes.Count);
        Assert.Equal(2, mergedResult.Model.Members.Count);
        Assert.Equal(1, mergedResult.Diagnostics.MergedNodeCount);

        var separateLines = new[]
        {
            new RawLineElement(
                new[] { 0.0, 0.0, 0.0 },
                new[] { 0.0, 0.0, 3.6 },
                new Dictionary<string, string> { ["str.role"] = "column" },
                "Columns"),
            new RawLineElement(
                new[] { 0.005, 0.0, 3.6 },
                new[] { 6.0, 0.0, 3.6 },
                new Dictionary<string, string> { ["str.role"] = "beam" },
                "Beams"),
        };

        var separateResult = TopologyBuilder.Build(
            separateLines,
            Array.Empty<RawAreaElement>(),
            Array.Empty<RawPointElement>(),
            new TopologyBuildOptions { NodeMergeToleranceM = 1.0e-3 });

        Assert.Equal(4, separateResult.Model.Nodes.Count);
        Assert.Equal(2, separateResult.Model.Members.Count);
        Assert.Equal(0, separateResult.Diagnostics.MergedNodeCount);
    }

    [Fact]
    public void SplitIntersections_SplitsCrossingBeamsAndPreservesOuterEndReleasesOnly()
    {
        var lines = new[]
        {
            new RawLineElement(
                new[] { 0.0, 3.0, 3.6 },
                new[] { 6.0, 3.0, 3.6 },
                new Dictionary<string, string>
                {
                    ["str.id"] = "BX",
                    ["str.role"] = "beam",
                    ["str.release"] = "pin",
                },
                "Beams"),
            new RawLineElement(
                new[] { 3.0, 0.0, 3.6 },
                new[] { 3.0, 6.0, 3.6 },
                new Dictionary<string, string>
                {
                    ["str.id"] = "BY",
                    ["str.role"] = "beam",
                    ["str.release"] = "i:M2M3",
                },
                "Beams"),
        };

        var result = TopologyBuilder.Build(
            lines,
            Array.Empty<RawAreaElement>(),
            Array.Empty<RawPointElement>(),
            new TopologyBuildOptions { SplitIntersections = true });

        Assert.Equal(5, result.Model.Nodes.Count);
        Assert.Equal(4, result.Model.Members.Count);
        Assert.Equal(2, result.Diagnostics.SplitMemberCount);

        UsmNode centerNode = Assert.Single(result.Model.Nodes, n =>
            Math.Abs(n.Xyz[0] - 3.0) < 1e-6
            && Math.Abs(n.Xyz[1] - 3.0) < 1e-6
            && Math.Abs(n.Xyz[2] - 3.6) < 1e-6);

        UsmMember bx1 = Assert.Single(result.Model.Members, m => m.Id == "BX_1");
        UsmMember bx2 = Assert.Single(result.Model.Members, m => m.Id == "BX_2");
        Assert.Equal(centerNode.Id, bx1.JNode);
        Assert.Equal(centerNode.Id, bx2.INode);
        Assert.Equal(new[] { false, false, false, false, true, true }, bx1.ReleasesI);
        Assert.Equal(new bool[6], bx1.ReleasesJ);
        Assert.Equal(new bool[6], bx2.ReleasesI);
        Assert.Equal(new[] { false, false, false, false, true, true }, bx2.ReleasesJ);

        UsmMember by1 = Assert.Single(result.Model.Members, m => m.Id == "BY_1");
        UsmMember by2 = Assert.Single(result.Model.Members, m => m.Id == "BY_2");
        Assert.Equal(centerNode.Id, by1.JNode);
        Assert.Equal(centerNode.Id, by2.INode);
        Assert.Equal(new[] { false, false, false, false, true, true }, by1.ReleasesI);
        Assert.Equal(new bool[6], by1.ReleasesJ);
        Assert.Equal(new bool[6], by2.ReleasesI);
        Assert.Equal(new bool[6], by2.ReleasesJ);
    }

    [Fact]
    public void DuplicateAndZeroLengthMembers_AreSkippedWithAccurateDiagnostics()
    {
        var lines = new[]
        {
            new RawLineElement(new[] { 0.0, 0.0, 0.0 }, new[] { 6.0, 0.0, 0.0 }, new Dictionary<string, string>(), "Beams"),
            new RawLineElement(new[] { 6.0, 0.0, 0.0 }, new[] { 0.0, 0.0, 0.0 }, new Dictionary<string, string>(), "Beams"),
            new RawLineElement(new[] { 1.0, 1.0, 0.0 }, new[] { 1.0, 1.0, 0.0 }, new Dictionary<string, string>(), "Beams"),
            new RawLineElement(new[] { 2.0, 0.0, 0.0 }, new[] { 2.0004, 0.0, 0.0 }, new Dictionary<string, string>(), "Beams"),
        };

        var result = TopologyBuilder.Build(
            lines,
            Array.Empty<RawAreaElement>(),
            Array.Empty<RawPointElement>(),
            new TopologyBuildOptions { NodeMergeToleranceM = 1.0e-3, MinMemberLengthM = 1.0e-3 });

        Assert.Single(result.Model.Members);
        Assert.Equal(1, result.Diagnostics.SkippedDuplicateMembers);
        Assert.Equal(2, result.Diagnostics.SkippedZeroLengthMembers);
        Assert.Equal(4, result.Diagnostics.InputLineCount);
    }

    [Fact]
    public void HangingNodeAndDegenerateAreas_AreDetectedInDiagnostics()
    {
        var lines = new[]
        {
            new RawLineElement(new[] { 0.0, 0.0, 0.0 }, new[] { 0.0, 0.0, 3.6 }, new Dictionary<string, string>(), "Columns"),
        };
        var areas = new[]
        {
            new RawAreaElement(
                new List<double[]>
                {
                    new[] { 0.0, 0.0, 3.6 },
                    new[] { 6.0, 0.0, 3.6 },
                },
                new Dictionary<string, string>(),
                "Slabs"),
            new RawAreaElement(
                new List<double[]>
                {
                    new[] { 0.0, 0.0, 0.0 },
                    new[] { 0.0, 0.0, 3.6 },
                    new[] { 0.0002, 0.0, 3.6 },
                },
                new Dictionary<string, string>(),
                "Slabs"),
        };
        var points = new[]
        {
            new RawPointElement(
                new[] { 99.0, 99.0, 0.0 },
                new Dictionary<string, string> { ["str.id"] = "N_HANG" },
                "Default"),
        };

        var result = TopologyBuilder.Build(lines, areas, points);

        Assert.Empty(result.Model.Areas);
        Assert.Equal(2, result.Diagnostics.SkippedDegenerateAreas);
        string hangingId = Assert.Single(result.Diagnostics.HangingNodeIds);
        Assert.Equal("N_HANG", hangingId);
        Assert.NotEmpty(result.Diagnostics.Warnings);
    }

    [Fact]
    public void UserTextParser_ParseRelease_HandlesSupportedSyntaxes()
    {
        var (pinI, pinJ) = UserTextParser.ParseRelease("pin");
        Assert.Equal(new[] { false, false, false, false, true, true }, pinI);
        Assert.Equal(new[] { false, false, false, false, true, true }, pinJ);

        var (namedI, namedJ) = UserTextParser.ParseRelease("i:M2M3;j:M2M3");
        Assert.Equal(new[] { false, false, false, false, true, true }, namedI);
        Assert.Equal(new[] { false, false, false, false, true, true }, namedJ);

        var (binI, binJ) = UserTextParser.ParseRelease("i:110000;j:000011");
        Assert.Equal(new[] { true, true, false, false, false, false }, binI);
        Assert.Equal(new[] { false, false, false, false, true, true }, binJ);

        var (emptyI, emptyJ) = UserTextParser.ParseRelease(null);
        Assert.Equal(new bool[6], emptyI);
        Assert.Equal(new bool[6], emptyJ);
    }

    [Theory]
    [InlineData("111111", new[] { true, true, true, true, true, true })]
    [InlineData("111000", new[] { true, true, true, false, false, false })]
    [InlineData("fixed", new[] { true, true, true, true, true, true })]
    [InlineData("pinned", new[] { true, true, true, false, false, false })]
    [InlineData("roller_z", new[] { false, false, true, false, false, false })]
    [InlineData("1,0,1,0,0,1", new[] { true, false, true, false, false, true })]
    public void UserTextParser_ParseRestraint_HandlesSupportedSyntaxes(string raw, bool[] expected)
    {
        Assert.Equal(expected, UserTextParser.ParseRestraint(raw));
    }

    [Fact]
    public void UserTextParser_ParseLoads_HandlesAreaLineAndPointLoads()
    {
        var (aVal, aDir) = UserTextParser.ParseAreaLoad("2.5");
        Assert.Equal(2.5, aVal, precision: 12);
        Assert.Equal("gravity", aDir);

        var (aVal2, aDir2) = UserTextParser.ParseAreaLoad("-3.0@global_z");
        Assert.Equal(-3.0, aVal2, precision: 12);
        Assert.Equal("global_z", aDir2);

        var (lI, lJ, lDir) = UserTextParser.ParseLineLoad("5.0,10.0@global_x");
        Assert.Equal(5.0, lI, precision: 12);
        Assert.Equal(10.0, lJ, precision: 12);
        Assert.Equal("global_x", lDir);

        var (lUniI, lUniJ, lUniDir) = UserTextParser.ParseLineLoad("8.5");
        Assert.Equal(8.5, lUniI, precision: 12);
        Assert.Equal(8.5, lUniJ, precision: 12);
        Assert.Equal("gravity", lUniDir);

        Assert.Equal(new[] { 0.0, 0.0, -15.0, 0.0, 0.0, 0.0 }, UserTextParser.ParsePointLoad("15@gravity"));
        Assert.Equal(new[] { 20.0, 0.0, 0.0, 0.0, 0.0, 0.0 }, UserTextParser.ParsePointLoad("20@global_x"));
        Assert.Equal(new[] { 1.0, 2.0, -3.0, 0.0, 0.0, 0.0 }, UserTextParser.ParsePointLoad("1,2,-3"));
        Assert.Equal(new[] { 1.0, 2.0, 3.0, 4.0, 5.0, 6.0 }, UserTextParser.ParsePointLoad("1,2,3,4,5,6"));

        Assert.Throws<FormatException>(() => UserTextParser.ParsePointLoad("1,2"));
    }

    [Fact]
    public void UnitScaleToMeters_ConvertsMillimeterInputsAndLoadsToUsmMeters()
    {
        var lines = new[]
        {
            new RawLineElement(
                new[] { 0.0, 0.0, 0.0 },
                new[] { 6000.0, 0.0, 3600.0 },
                new Dictionary<string, string>
                {
                    ["str.role"] = "brace",
                    ["str.section"] = "H400x200x8x13",
                    ["str.beta"] = "90",
                    ["str.load.DEAD"] = "4.0@gravity",
                },
                "Braces"),
            new RawLineElement(
                new[] { 6000.4, 0.0, 3600.0 },
                new[] { 12000.0, 0.0, 3600.0 },
                new Dictionary<string, string>
                {
                    ["str.role"] = "beam",
                    ["str.section"] = "BEAM_300x600",
                },
                "Beams"),
        };

        var result = TopologyBuilder.Build(
            lines,
            Array.Empty<RawAreaElement>(),
            Array.Empty<RawPointElement>(),
            new TopologyBuildOptions
            {
                UnitScaleToMeters = 0.001,
                NodeMergeToleranceM = 1.0e-3,
            });

        Assert.Equal(3, result.Model.Nodes.Count);
        Assert.Equal(1, result.Diagnostics.MergedNodeCount);

        UsmMember brace = Assert.Single(result.Model.Members, m => m.Role == "brace");
        Assert.Equal(90.0, brace.Beta, precision: 12);
        LocalAxes expectedAxes = LocalAxesCalculator.ComputeCsiAxes(
            new[] { 0.0, 0.0, 0.0 },
            new[] { 6.0, 0.0, 3.6 },
            90.0);
        for (int i = 0; i < 3; i++)
        {
            Assert.Equal(expectedAxes.E1[i], brace.LocalAxes.E1[i], precision: 12);
            Assert.Equal(expectedAxes.E2[i], brace.LocalAxes.E2[i], precision: 12);
            Assert.Equal(expectedAxes.E3[i], brace.LocalAxes.E3[i], precision: 12);
        }

        LineLoad lineLoad = Assert.Single(result.Model.Loads.Line);
        Assert.Equal("DEAD", lineLoad.Pattern);
        Assert.Equal(4.0, lineLoad.ValI, precision: 12);
    }

    [Fact]
    public void ResolveEffectiveScaleToMeters_DetectsMeterCoordinatesInMillimetersDocAndHonorsOverride()
    {
        var meterInMmDocLines = new[]
        {
            new RawLineElement(new[] { 0.0, 0.0, 2.0 }, new[] { 0.0, 0.0, 15.0 }, new Dictionary<string, string>(), "COL"),
            new RawLineElement(new[] { 0.0, 0.0, 15.0 }, new[] { 12.0, 0.0, 15.0 }, new Dictionary<string, string>(), "BEAM"),
            new RawLineElement(new[] { 0.0, 0.0, 15.0 }, new[] { 0.0, 12.0, 46.0 }, new Dictionary<string, string>(), "RAKER"),
        };

        // Meter-scale model in Millimeters template (docScale = 0.001) should auto-correct to 1.0
        var (autoScale, warn) = TopologyBuilder.ResolveEffectiveScaleToMeters(
            meterInMmDocLines, Array.Empty<RawAreaElement>(), 0.001);
        Assert.Equal(1.0, autoScale, precision: 12);
        Assert.NotNull(warn);

        // True millimeter structural model (3600 mm column, 6000 mm beam) must retain 0.001
        var trueMmLines = new[]
        {
            new RawLineElement(new[] { 0.0, 0.0, 0.0 }, new[] { 0.0, 0.0, 3600.0 }, new Dictionary<string, string>(), "COL"),
            new RawLineElement(new[] { 0.0, 0.0, 3600.0 }, new[] { 6000.0, 0.0, 3600.0 }, new Dictionary<string, string>(), "BEAM"),
        };
        var (mmScale, mmWarn) = TopologyBuilder.ResolveEffectiveScaleToMeters(
            trueMmLines, Array.Empty<RawAreaElement>(), 0.001);
        Assert.Equal(0.001, mmScale, precision: 12);
        Assert.Null(mmWarn);

        // Explicit override always takes precedence
        var (forcedScale, forcedWarn) = TopologyBuilder.ResolveEffectiveScaleToMeters(
            meterInMmDocLines, Array.Empty<RawAreaElement>(), 0.001, explicitScaleOverride: 0.001);
        Assert.Equal(0.001, forcedScale, precision: 12);
        Assert.Null(forcedWarn);
    }

    [Fact]
    public void DocumentMetadata_AppliesProjectNamePatternsAndGeneratesGb50009Combos()
    {
        var lines = new[]
        {
            new RawLineElement(
                new[] { 0.0, 0.0, 3.6 },
                new[] { 6.0, 0.0, 3.6 },
                new Dictionary<string, string>
                {
                    ["str.role"] = "beam",
                    ["str.load.DEAD"] = "10.0@gravity",
                    ["str.load.LIVE"] = "5.0@gravity",
                },
                "Beams"),
        };
        var points = new[]
        {
            new RawPointElement(
                new[] { 0.0, 0.0, 3.6 },
                new Dictionary<string, string>
                {
                    ["str.restraint"] = "fixed",
                    ["str.load.WIND_X"] = "20@global_x",
                },
                "Supports"),
            new RawPointElement(
                new[] { 6.0, 0.0, 3.6 },
                new Dictionary<string, string>(),
                "支座"),
        };

        var result = TopologyBuilder.Build(
            lines,
            Array.Empty<RawAreaElement>(),
            points,
            new TopologyBuildOptions
            {
                AutoGenerateGb50009Combos = true,
                DocumentMetadata = new Dictionary<string, string>
                {
                    ["str.project"] = "MetaProject",
                    ["str.pattern.DEAD"] = "dead:1.0",
                    ["str.pattern.LIVE"] = "live:0.0",
                    ["str.pattern.WIND_X"] = "wind:0.0",
                },
            });

        Assert.Equal("MetaProject", result.Model.Meta.Project);
        Assert.Equal(3, result.Model.LoadPatterns.Count);
        Assert.Equal(7, result.Model.Combinations.Count);
        Assert.Contains(result.Model.Combinations, c => c.Id == "ULS_1.3D_1.05L_1.5W");
        Assert.Equal(new[] { true, true, true, true, true, true }, result.Model.Nodes[0].Restraint);
        Assert.Equal(new[] { true, true, true, false, false, false }, result.Model.Nodes[1].Restraint);
    }

    [Fact]
    public void AreasWithThicknessAndLoads_ConvertProperlyAndInferTypes()
    {
        var areas = new[]
        {
            new RawAreaElement(
                new List<double[]>
                {
                    new[] { 0.0, 0.0, 3.6 },
                    new[] { 6.0, 0.0, 3.6 },
                    new[] { 6.0, 6.0, 3.6 },
                    new[] { 0.0, 6.0, 3.6 },
                },
                new Dictionary<string, string>
                {
                    ["str.id"] = "S1",
                    ["str.thickness"] = "180",
                    ["str.load.DEAD"] = "1.5@gravity",
                    ["str.load.LIVE"] = "2.0@gravity",
                },
                "楼板"),
            new RawAreaElement(
                new List<double[]>
                {
                    new[] { 0.0, 0.0, 0.0 },
                    new[] { 6.0, 0.0, 0.0 },
                    new[] { 6.0, 0.0, 3.6 },
                    new[] { 0.0, 0.0, 3.6 },
                },
                new Dictionary<string, string>
                {
                    ["str.id"] = "W1",
                    ["str.section"] = "WALL_250",
                    ["str.material"] = "C35",
                },
                "剪力墙"),
        };

        var result = TopologyBuilder.Build(
            Array.Empty<RawLineElement>(),
            areas,
            Array.Empty<RawPointElement>());

        Assert.Equal(2, result.Model.Areas.Count);
        UsmArea slab = Assert.Single(result.Model.Areas, a => a.Id == "S1");
        Assert.Equal("slab", slab.Type);
        Assert.Equal(0.18, slab.Thickness, precision: 12);

        UsmArea wall = Assert.Single(result.Model.Areas, a => a.Id == "W1");
        Assert.Equal("wall", wall.Type);
        Assert.Equal(0.25, wall.Thickness, precision: 12);
        Assert.Equal("C35", wall.MaterialId);

        Assert.Equal(2, result.Model.Loads.Area.Count);
        Assert.Equal(2, result.Model.Combinations.Count);
    }

    [Fact]
    public void SampleBuilder_SixStoryWallFrame_MatchesCanonicalCountsLoadsAndValidation()
    {
        UsmModel model = SampleBuilder.CreateSixStoryWallFrame();

        Assert.Empty(UsmValidator.Validate(model));
        Assert.Equal(112, model.Nodes.Count);
        Assert.Equal(240, model.Members.Count);
        Assert.Equal(96, model.Members.Count(m => m.Role == "column"));
        Assert.Equal(144, model.Members.Count(m => m.Role == "beam"));
        Assert.Equal(24, model.Areas.Count(a => a.Type == "wall"));
        Assert.Equal(54, model.Areas.Count(a => a.Type == "slab"));
        Assert.Equal(16, model.Nodes.Count(n => n.Restraint.All(r => r)));
        Assert.Equal(108, model.Loads.Area.Count);
        Assert.Equal(24, model.Loads.Point.Count);
        Assert.Equal(600.0, model.Loads.Point.Sum(p => p.Forces[0]), precision: 9);
        Assert.Equal(7, model.Combinations.Count);
    }

    [Fact]
    public void SampleBuilder_TenByTenSpaceGrid_MatchesCanonicalCountsReleasesAndLoads()
    {
        UsmModel model = SampleBuilder.CreateTenByTenSpaceGrid();

        Assert.Empty(UsmValidator.Validate(model));
        Assert.Equal(221, model.Nodes.Count);
        Assert.Equal(800, model.Members.Count);
        Assert.All(model.Members, m =>
        {
            Assert.Equal("truss", m.Role);
            Assert.Equal(new[] { false, false, false, false, true, true }, m.ReleasesI);
            Assert.Equal(new[] { false, false, false, false, true, true }, m.ReleasesJ);
        });
        Assert.Equal(40, model.Nodes.Count(n =>
            n.Restraint[0] && n.Restraint[1] && n.Restraint[2]
            && !n.Restraint[3] && !n.Restraint[4] && !n.Restraint[5]));
        Assert.Equal(242, model.Loads.Point.Count);
        Assert.Equal(-242.0, model.Loads.Point.Where(p => p.Pattern == "DEAD").Sum(p => p.Forces[2]), precision: 9);
        Assert.Equal(-242.0, model.Loads.Point.Where(p => p.Pattern == "LIVE").Sum(p => p.Forces[2]), precision: 9);
        Assert.Equal(2, model.Combinations.Count);
    }
}
