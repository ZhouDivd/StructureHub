using System.Text.Json;
using StructAI.Core;
using StructAI.Etabs;
using Xunit;

namespace StructAI.Tests;

public class EquilibriumAndLockTests
{
    private static UsmModel CreatePortalWithAreaAndPointLoads()
    {
        var model = new UsmModel
        {
            Meta = new UsmMeta { Project = "EquilibriumTest" },
            Materials = { GbLibrary.Concrete("C30") },
            Sections =
            {
                new UsmSection
                {
                    Id = "COL_400x400",
                    Shape = "rect",
                    Dims = new Dictionary<string, double> { ["h"] = 0.4, ["b"] = 0.4 },
                    MaterialId = "C30",
                },
                new UsmSection
                {
                    Id = "SLAB_120",
                    Shape = "slab",
                    Dims = new Dictionary<string, double> { ["thickness"] = 0.12 },
                    MaterialId = "C30",
                },
            },
            Nodes =
            {
                new UsmNode { Id = "B00", Xyz = new[] { 0.0, 0.0, 0.0 }, Restraint = new[] { true, true, true, true, true, true } },
                new UsmNode { Id = "B10", Xyz = new[] { 6.0, 0.0, 0.0 }, Restraint = new[] { true, true, true, true, true, true } },
                new UsmNode { Id = "B11", Xyz = new[] { 6.0, 6.0, 0.0 }, Restraint = new[] { true, true, true, true, true, true } },
                new UsmNode { Id = "B01", Xyz = new[] { 0.0, 6.0, 0.0 }, Restraint = new[] { true, true, true, true, true, true } },
                new UsmNode { Id = "T00", Xyz = new[] { 0.0, 0.0, 4.0 } },
                new UsmNode { Id = "T10", Xyz = new[] { 6.0, 0.0, 4.0 } },
                new UsmNode { Id = "T11", Xyz = new[] { 6.0, 6.0, 4.0 } },
                new UsmNode { Id = "T01", Xyz = new[] { 0.0, 6.0, 4.0 } },
            },
        };

        var nodeMap = model.Nodes.ToDictionary(n => n.Id, n => n.Xyz);
        (string b, string t)[] cols = { ("B00", "T00"), ("B10", "T10"), ("B11", "T11"), ("B01", "T01") };
        for (int i = 0; i < cols.Length; i++)
        {
            model.Members.Add(new UsmMember
            {
                Id = $"C{i}",
                INode = cols[i].b,
                JNode = cols[i].t,
                SectionId = "COL_400x400",
                Role = "column",
                LocalAxes = LocalAxesCalculator.ComputeCsiAxes(nodeMap[cols[i].b], nodeMap[cols[i].t]),
            });
        }

        model.Areas.Add(new UsmArea
        {
            Id = "S1",
            NodeIds = new List<string> { "T00", "T10", "T11", "T01" },
            Type = "slab",
            Thickness = 0.12,
            MaterialId = "C30",
            SectionId = "SLAB_120",
        });

        model.LoadPatterns.Add(new UsmLoadPattern { Id = "LIVE", Type = "live", SelfWeightFactor = 0.0 });
        model.LoadPatterns.Add(new UsmLoadPattern { Id = "WIND_X", Type = "wind", SelfWeightFactor = 0.0 });

        // 36 m^2 * 2.5 kN/m^2 = 90.0 kN downward (-Z)
        model.Loads.Area.Add(new AreaLoad
        {
            AreaId = "S1",
            Pattern = "LIVE",
            Direction = "gravity",
            Value = 2.5,
        });

        // 100.0 kN lateral +X
        model.Loads.Point.Add(new PointLoad
        {
            NodeId = "T00",
            Pattern = "WIND_X",
            Forces = new[] { 100.0, 0.0, 0.0, 0.0, 0.0, 0.0 },
        });

        return model;
    }

    [Fact]
    public void ExactGravityAreaLoadAndLateralPointLoadPassWithinZeroPointOnePercent()
    {
        UsmModel model = CreatePortalWithAreaAndPointLoads();
        model.Results = new UsmResults
        {
            BaseReactions =
            {
                ["LIVE"] = new ReactionResult { Fz = 90.0 },
                ["WIND_X"] = new ReactionResult { Fx = -100.0 },
            },
        };

        EquilibriumReport report = EquilibriumChecker.AssertBalanced(model);
        Assert.True(report.AllPassed);
        Assert.Equal(2, report.Cases.Count);
        Assert.All(report.Cases, c =>
        {
            Assert.False(c.HasSelfWeight);
            Assert.True(c.Passed);
            Assert.Equal(0.001, c.Tolerance, precision: 9);
            Assert.True(c.MaxRelativeError < 1e-12);
        });
    }

    [Fact]
    public void SlightImbalanceAboveZeroPointOnePercentFailsNonSelfWeightPattern()
    {
        UsmModel model = CreatePortalWithAreaAndPointLoads();
        model.Results = new UsmResults
        {
            BaseReactions =
            {
                ["LIVE"] = new ReactionResult { Fz = 90.0 },
                // 0.2% error on WIND_X (100.0 kN applied vs -99.8 kN reaction)
                ["WIND_X"] = new ReactionResult { Fx = -99.8 },
            },
        };

        EquilibriumReport report = EquilibriumChecker.Evaluate(model);
        Assert.False(report.AllPassed);

        EquilibriumCaseReport windCase = report.Cases.Single(c => c.PatternId == "WIND_X");
        Assert.False(windCase.Passed);
        Assert.InRange(windCase.MaxRelativeError, 0.0019, 0.0021);
        Assert.Equal(0.2, windCase.ResidualFx, precision: 9);

        var ex = Assert.Throws<InvalidOperationException>(() => EquilibriumChecker.AssertBalanced(model));
        Assert.Contains("Global equilibrium check failed", ex.Message);
    }

    [Fact]
    public void SelfWeightWithOverlapDeductionPassesFivePercentToleranceAndFailsSixPercent()
    {
        UsmModel model = CreatePortalWithAreaAndPointLoads();
        model.LoadPatterns.Clear();
        model.Loads.Area.Clear();
        model.Loads.Point.Clear();
        model.LoadPatterns.Add(new UsmLoadPattern { Id = "DEAD", Type = "dead", SelfWeightFactor = 1.0 });

        // Theoretical weight:
        // 4 columns * 4.0 m * (0.4 * 0.4 m^2) * 25 kN/m^3 = 64.0 kN
        // 1 slab * 36.0 m^2 * 0.12 m * 25 kN/m^3 = 108.0 kN
        // Total = 172.0 kN
        const double theoreticalWeight = 172.0;

        // 2.3% concrete overlap deduction -> within 5% tolerance
        model.Results = new UsmResults
        {
            BaseReactions =
            {
                ["DEAD"] = new ReactionResult { Fz = theoreticalWeight * (1.0 - 0.023) },
            },
        };

        EquilibriumReport passReport = EquilibriumChecker.AssertBalanced(model);
        Assert.True(passReport.AllPassed);
        EquilibriumCaseReport passCase = Assert.Single(passReport.Cases);
        Assert.True(passCase.HasSelfWeight);
        Assert.Equal(-theoreticalWeight, passCase.ExpectedSelfWeightFz, precision: 9);
        Assert.Equal(0.05, passCase.Tolerance, precision: 9);
        Assert.InRange(passCase.MaxRelativeError, 0.0229, 0.0231);

        // 6.0% imbalance -> exceeds 5% tolerance
        model.Results.BaseReactions["DEAD"] = new ReactionResult { Fz = theoreticalWeight * (1.0 - 0.06) };
        EquilibriumReport failReport = EquilibriumChecker.Evaluate(model);
        Assert.False(failReport.AllPassed);
        Assert.False(Assert.Single(failReport.Cases).Passed);
        Assert.Throws<InvalidOperationException>(() => EquilibriumChecker.AssertBalanced(model));
    }

    [Fact]
    public void LineLoadGravityAndGlobalXRespectSignAndPartialSpanConventions()
    {
        UsmModel model = CreatePortalWithAreaAndPointLoads();
        model.LoadPatterns.Clear();
        model.Loads.Area.Clear();
        model.Loads.Point.Clear();

        var p1 = model.Nodes.First(n => n.Id == "T00").Xyz;
        var p2 = model.Nodes.First(n => n.Id == "T10").Xyz;
        model.Members.Add(new UsmMember
        {
            Id = "B1",
            INode = "T00",
            JNode = "T10",
            SectionId = "COL_400x400",
            Role = "beam",
            LocalAxes = LocalAxesCalculator.ComputeCsiAxes(p1, p2),
        });

        model.LoadPatterns.Add(new UsmLoadPattern { Id = "LINE_G", Type = "live", SelfWeightFactor = 0.0 });
        model.LoadPatterns.Add(new UsmLoadPattern { Id = "LINE_X", Type = "wind", SelfWeightFactor = 0.0 });

        // Trapezoidal load over [0.25, 0.75] of 6.0 m beam = 3.0 m span, avg 15.0 kN/m -> 45.0 kN downward (-Z)
        model.Loads.Line.Add(new LineLoad
        {
            MemberId = "B1",
            Pattern = "LINE_G",
            Direction = "gravity",
            DistI = 0.25,
            DistJ = 0.75,
            ValI = 10.0,
            ValJ = 20.0,
        });

        // Uniform +global_x load over full 6.0 m beam at 5.0 kN/m -> +30.0 kN (+X)
        model.Loads.Line.Add(new LineLoad
        {
            MemberId = "B1",
            Pattern = "LINE_X",
            Direction = "global_x",
            DistI = 0.0,
            DistJ = 1.0,
            ValI = 5.0,
            ValJ = 5.0,
        });

        model.Results = new UsmResults
        {
            BaseReactions =
            {
                ["LINE_G"] = new ReactionResult { Fz = 45.0 },
                ["LINE_X"] = new ReactionResult { Fx = -30.0 },
            },
        };

        EquilibriumReport report = EquilibriumChecker.AssertBalanced(model);
        Assert.True(report.AllPassed);

        EquilibriumCaseReport gCase = report.Cases.Single(c => c.PatternId == "LINE_G");
        Assert.Equal(-45.0, gCase.ExpectedAppliedFz, precision: 9);

        EquilibriumCaseReport xCase = report.Cases.Single(c => c.PatternId == "LINE_X");
        Assert.Equal(30.0, xCase.ExpectedAppliedFx, precision: 9);

        // Wrong sign on reaction must fail cleanly
        model.Results.BaseReactions["LINE_X"] = new ReactionResult { Fx = 30.0 };
        Assert.False(EquilibriumChecker.Evaluate(model).AllPassed);
    }

    [Fact]
    public void MissingResultsOrEmptyReactionsFailCleanly()
    {
        UsmModel model = CreatePortalWithAreaAndPointLoads();
        model.Results = null;

        EquilibriumReport nullReport = EquilibriumChecker.Evaluate(model);
        Assert.False(nullReport.AllPassed);
        Assert.Empty(nullReport.Cases);
        Assert.Contains("No base reactions", nullReport.Summary);
        Assert.Throws<InvalidOperationException>(() => EquilibriumChecker.AssertBalanced(model));

        model.Results = new UsmResults();
        EquilibriumReport emptyReport = EquilibriumChecker.Evaluate(model);
        Assert.False(emptyReport.AllPassed);
        Assert.Empty(emptyReport.Cases);
        Assert.Throws<InvalidOperationException>(() => EquilibriumChecker.AssertBalanced(model));

        model.Results.BaseReactions["UNKNOWN_PATTERN"] = new ReactionResult { Fz = 10.0 };
        EquilibriumReport unmatchedReport = EquilibriumChecker.Evaluate(model);
        Assert.False(unmatchedReport.AllPassed);
        Assert.Empty(unmatchedReport.Cases);
        Assert.Contains("No matching load patterns", unmatchedReport.Summary);
    }

    [Fact]
    public void EquilibriumReportJsonDtoSerializesWithSnakeCaseProperties()
    {
        UsmModel model = CreatePortalWithAreaAndPointLoads();
        model.Results = new UsmResults
        {
            BaseReactions =
            {
                ["LIVE"] = new ReactionResult { Fz = 90.0 },
                ["WIND_X"] = new ReactionResult { Fx = -100.0 },
            },
        };

        EquilibriumReport report = EquilibriumChecker.AssertBalanced(model);
        var dto = new Program.CliResultJson
        {
            Ok = true,
            Command = "run",
            InputUsm = "in.json",
            OutputUsm = "out.json",
            Edb = null,
            BaseReactions = model.Results.BaseReactions,
            Equilibrium = Program.EquilibriumReportJson.FromReport(report),
        };

        string json = JsonSerializer.Serialize(dto);
        using JsonDocument doc = JsonDocument.Parse(json);
        JsonElement root = doc.RootElement;

        Assert.True(root.GetProperty("ok").GetBoolean());
        Assert.Equal("run", root.GetProperty("command").GetString());
        JsonElement eq = root.GetProperty("equilibrium");
        Assert.True(eq.GetProperty("all_passed").GetBoolean());
        JsonElement firstCase = eq.GetProperty("cases")[0];
        Assert.True(firstCase.TryGetProperty("pattern_id", out _));
        Assert.True(firstCase.TryGetProperty("has_self_weight", out _));
        Assert.True(firstCase.TryGetProperty("expected_applied_fz", out _));
        Assert.True(firstCase.TryGetProperty("expected_self_weight_fz", out _));
        Assert.True(firstCase.TryGetProperty("actual_reaction_fz", out _));
        Assert.True(firstCase.TryGetProperty("residual_fz", out _));
        Assert.True(firstCase.TryGetProperty("max_relative_error", out _));
        Assert.True(firstCase.TryGetProperty("tolerance", out _));
        Assert.True(firstCase.TryGetProperty("passed", out _));
    }

    [Fact]
    public async Task ComProcessLockHoldsExclusiveLockBlocksConcurrentAcquireAndReleasesOnDispose()
    {
        string tempDir = Path.Combine(Path.GetTempPath(), $"structai_lock_{Guid.NewGuid():N}");
        string lockPath = Path.Combine(tempDir, "nested", "etabs_com.lock");

        try
        {
            ComProcessLock firstLock = ComProcessLock.Acquire(lockPath, TimeSpan.FromSeconds(2));
            try
            {
                Assert.True(File.Exists(lockPath));
                Assert.Equal(Path.GetFullPath(lockPath), firstLock.LockPath);

                // Direct exclusive FileStream open must fail while lock is held.
                Assert.Throws<IOException>(() =>
                    new FileStream(lockPath, FileMode.Open, FileAccess.ReadWrite, FileShare.None));

                // Second concurrent Acquire with 150 ms timeout must throw TimeoutException.
                TimeoutException timeoutEx = await Assert.ThrowsAsync<TimeoutException>(() =>
                    Task.Run(() => ComProcessLock.Acquire(
                        lockPath,
                        timeout: TimeSpan.FromMilliseconds(150),
                        pollInterval: TimeSpan.FromMilliseconds(25))));
                Assert.Contains(Path.GetFileName(lockPath), timeoutEx.Message);
            }
            finally
            {
                firstLock.Dispose();
                // Double dispose must be safe and idempotent.
                firstLock.Dispose();
            }

            // Once disposed, second Acquire must succeed immediately.
            using ComProcessLock secondLock = ComProcessLock.Acquire(
                lockPath,
                timeout: TimeSpan.FromMilliseconds(500),
                pollInterval: TimeSpan.FromMilliseconds(20));
            Assert.True(File.Exists(lockPath));
        }
        finally
        {
            try
            {
                if (Directory.Exists(tempDir))
                {
                    Directory.Delete(tempDir, recursive: true);
                }
            }
            catch
            {
                // Ignore temp cleanup errors.
            }
        }
    }

    [Fact]
    public void EtabsRunnerImplementsICsiAdapterInterface()
    {
        ICsiAdapter adapter = new EtabsRunner();
        Assert.NotNull(adapter);
        Assert.IsType<EtabsRunner>(adapter);
    }

    [Fact]
    public void ProgramMainHelpReturnsZero()
    {
        Assert.Equal(0, Program.Main(new[] { "--help" }));
        Assert.Equal(0, Program.Main(new[] { "-h" }));
        Assert.Equal(0, Program.Main(Array.Empty<string>()));
    }

    [Fact]
    public void ProgramMainSampleWallFrameAndSampleGridGenerateValidUsmJsonFiles()
    {
        string tempDir = Path.Combine(Path.GetTempPath(), $"structai_cli_{Guid.NewGuid():N}");
        Directory.CreateDirectory(tempDir);

        try
        {
            string framePath = Path.Combine(tempDir, "frame.json");
            string wallPath = Path.Combine(tempDir, "wall_frame.json");
            string gridPath = Path.Combine(tempDir, "grid.json");

            Assert.Equal(0, Program.Main(new[] { "sample-frame", framePath }));
            Assert.Equal(0, Program.Main(new[] { "sample-wall-frame", wallPath }));
            Assert.Equal(0, Program.Main(new[] { "sample-grid", gridPath }));

            Assert.True(File.Exists(framePath));
            Assert.True(File.Exists(wallPath));
            Assert.True(File.Exists(gridPath));

            UsmModel wallModel = UsmSerializer.Load(wallPath);
            Assert.Empty(UsmValidator.Validate(wallModel));
            Assert.Equal(112, wallModel.Nodes.Count);
            Assert.Equal(240, wallModel.Members.Count);
            Assert.Equal(78, wallModel.Areas.Count);

            UsmModel gridModel = UsmSerializer.Load(gridPath);
            Assert.Empty(UsmValidator.Validate(gridModel));
            Assert.Equal(221, gridModel.Nodes.Count);
            Assert.Equal(800, gridModel.Members.Count);
            Assert.Empty(gridModel.Areas);
        }
        finally
        {
            if (Directory.Exists(tempDir))
            {
                Directory.Delete(tempDir, recursive: true);
            }
        }
    }

    [Fact]
    public void ProgramMainUnknownCommandAndInvalidArgsReturnTwo()
    {
        Assert.Equal(2, Program.Main(new[] { "unknown-subcommand" }));
        Assert.Equal(2, Program.Main(new[] { "sample-wall-frame" }));
        Assert.Equal(2, Program.Main(new[] { "push", "in.json" }));
        Assert.Equal(2, Program.Main(new[] { "run", "in.json" }));
        Assert.Equal(2, Program.Main(new[] { "pull", "in.json", "model.edb" }));
        Assert.Equal(2, Program.Main(new[] { "run", "in.json", "out.json", "--bogus-flag" }));
    }
}
