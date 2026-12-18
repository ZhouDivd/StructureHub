using System.Text.Json;
using Microsoft.Data.Sqlite;
using StructAI.Core;
using StructAI.Yjk;
using Xunit;

namespace StructAI.Tests;

public sealed class YjkStoryAssemblyTests
{
    private static string TempYdbPath(string name)
    {
        string dir = Path.Combine(Path.GetTempPath(), "structai_yjk_story_tests", Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        return Path.Combine(dir, name);
    }

    private static int CountRows(SqliteConnection conn, string table)
    {
        using var cmd = conn.CreateCommand();
        cmd.CommandText = $"SELECT COUNT(*) FROM {table}";
        return Convert.ToInt32(cmd.ExecuteScalar());
    }

    private static UsmModel BuildEightStoryModelWithSharedStdFloors()
    {
        var model = new UsmModel();
        model.Meta.Project = "EightStoryStdFloorTest";

        model.Materials.Add(new UsmMaterial
        {
            Id = "C30",
            Type = "concrete",
            Grade = "C30",
            E = 3.0e7,
            Nu = 0.2,
            Density = 25.0,
        });
        model.Sections.Add(new UsmSection
        {
            Id = "COL500",
            Shape = "rect",
            MaterialId = "C30",
            Dims = new Dictionary<string, double> { ["b"] = 0.5, ["h"] = 0.5 },
        });
        model.Sections.Add(new UsmSection
        {
            Id = "BM300x600",
            Shape = "rect",
            MaterialId = "C30",
            Dims = new Dictionary<string, double> { ["b"] = 0.3, ["h"] = 0.6 },
        });
        model.Sections.Add(new UsmSection
        {
            Id = "BM250x500",
            Shape = "rect",
            MaterialId = "C30",
            Dims = new Dictionary<string, double> { ["b"] = 0.25, ["h"] = 0.5 },
        });

        model.LoadPatterns.Add(new UsmLoadPattern { Id = "DEAD", Type = "dead", SelfWeightFactor = 1.0 });
        model.LoadPatterns.Add(new UsmLoadPattern { Id = "LIVE", Type = "live", SelfWeightFactor = 0.0 });

        var storyDefs = new (int No, string Name, int StdFlrNo, double BotZ, double Height, bool IsBasement)[]
        {
            (1, "B1", 1, -4.55, 4.55, true),
            (2, "1F", 3, 0.00, 4.20, false),
            (3, "2F", 2, 4.20, 3.60, false),
            (4, "3F", 2, 7.80, 3.60, false),
            (5, "4F", 2, 11.40, 3.60, false),
            (6, "5F", 2, 15.00, 3.60, false),
            (7, "6F", 2, 18.60, 3.60, false),
            (8, "RF", 4, 22.20, 3.90, false),
        };

        foreach (var s in storyDefs)
        {
            model.Stories.Add(new UsmStory
            {
                No = s.No,
                Name = s.Name,
                StdFlrNo = s.StdFlrNo,
                BottomZ = s.BotZ,
                Height = s.Height,
                IsBasement = s.IsBasement,
            });
        }

        double[,] corners = { { 0.0, 0.0 }, { 6.0, 0.0 }, { 6.0, 6.0 }, { 0.0, 6.0 } };

        // Level 0 (base at -4.55m) + top of each story
        var levelNodes = new List<string[]>();
        string[] baseIds = new string[4];
        for (int c = 0; c < 4; c++)
        {
            string nid = $"N_BASE_{c}";
            baseIds[c] = nid;
            model.Nodes.Add(new UsmNode
            {
                Id = nid,
                Xyz = new[] { corners[c, 0], corners[c, 1], storyDefs[0].BotZ },
                Restraint = new[] { true, true, true, true, true, true },
            });
        }
        levelNodes.Add(baseIds);

        for (int si = 0; si < storyDefs.Length; si++)
        {
            var s = storyDefs[si];
            double topZ = s.BotZ + s.Height;
            string[] botIds = levelNodes[si];
            string[] topIds = new string[4];
            for (int c = 0; c < 4; c++)
            {
                string nid = $"N_{s.Name}_{c}";
                topIds[c] = nid;
                model.Nodes.Add(new UsmNode
                {
                    Id = nid,
                    Xyz = new[] { corners[c, 0], corners[c, 1], topZ },
                });

                model.Members.Add(new UsmMember
                {
                    Id = $"C_{s.Name}_{c}",
                    INode = botIds[c],
                    JNode = nid,
                    SectionId = "COL500",
                    Role = "column",
                });
            }
            levelNodes.Add(topIds);

            for (int b = 0; b < 4; b++)
            {
                string beamId = $"B_{s.Name}_{b}";
                model.Members.Add(new UsmMember
                {
                    Id = beamId,
                    INode = topIds[b],
                    JNode = topIds[(b + 1) % 4],
                    SectionId = "BM300x600",
                    Role = "beam",
                });
                model.Loads.Line.Add(new LineLoad
                {
                    MemberId = beamId,
                    Pattern = "DEAD",
                    Direction = "gravity",
                    ValI = 10.0,
                    ValJ = 10.0,
                });
            }

            string slabId = $"S_{s.Name}";
            model.Areas.Add(new UsmArea
            {
                Id = slabId,
                Type = "slab",
                Thickness = 0.15,
                MaterialId = "C30",
                NodeIds = new List<string>(topIds),
            });
            model.Loads.Area.Add(new AreaLoad
            {
                AreaId = slabId,
                Pattern = "LIVE",
                Direction = "gravity",
                Value = 2.0,
            });
        }

        return model;
    }

    [Fact]
    public void Export_EightStoryWithSharedStandardFloors_ReusesStdFlrAndMapsAllNaturalStories()
    {
        UsmModel model = BuildEightStoryModelWithSharedStdFloors();
        Assert.True(UsmStructureClassifier.HasStoryConcept(model));

        string ydbPath = TempYdbPath("eight_story_stdflr.ydb");
        try
        {
            var pre = new YjkPreprocessParams { BasementFloors = 0, RigidDiaphragm = true };
            var report = YjkExporter.Export(
                model,
                ydbPath,
                new YdbExportOptions { PreprocessParams = pre });

            Assert.True(report.Ok);
            Assert.Equal(8, report.StoryCount);
            Assert.Equal(0, pre.BasementFloors); // caller instance is not permanently mutated

            // 4 unique standard floors: B1 (StdFlrNo=1), 1F (StdFlrNo=3), 2F..6F (StdFlrNo=2), RF (StdFlrNo=4)
            Assert.Equal(16, report.ColumnCount);
            Assert.Equal(16, report.BeamCount);
            Assert.Equal(4, report.SlabCount);

            using var conn = new SqliteConnection(new SqliteConnectionStringBuilder { DataSource = ydbPath, Pooling = false }.ToString());
            conn.Open();

            Assert.Equal(4, CountRows(conn, "tblStdFlr"));
            Assert.Equal(8, CountRows(conn, "tblFloor"));
            Assert.Equal(4 * 24, CountRows(conn, "tblStdFlrPara"));
            Assert.Equal(16, CountRows(conn, "tblColSeg"));
            Assert.Equal(16, CountRows(conn, "tblBeamSeg"));
            Assert.Equal(4, CountRows(conn, "tblSlab"));
            Assert.Equal(16, CountRows(conn, "tblLoadSeg"));

            // Verify BasementCount override applied to tblProjectPara ID 104
            using (var cmd = conn.CreateCommand())
            {
                cmd.CommandText = "SELECT ParaVal FROM tblProjectPara WHERE ID=104";
                Assert.Equal("1", Convert.ToString(cmd.ExecuteScalar()));
            }

            // Verify tblFloor rows: exact Name, LevelB, Height, and shared StdFlrID for 2F..6F
            var floorRows = new List<(int No, string Name, int StdFlrId, double LevelB, double Height)>();
            using (var cmd = conn.CreateCommand())
            {
                cmd.CommandText = "SELECT No_, Name, StdFlrID, LevelB, Height FROM tblFloor ORDER BY No_";
                using var r = cmd.ExecuteReader();
                while (r.Read())
                {
                    floorRows.Add((r.GetInt32(0), r.GetString(1), r.GetInt32(2), r.GetDouble(3), r.GetDouble(4)));
                }
            }

            Assert.Equal(8, floorRows.Count);
            Assert.Equal(new[] { "B1", "1F", "2F", "3F", "4F", "5F", "6F", "RF" }, floorRows.Select(f => f.Name).ToArray());

            Assert.Equal((-4550.0, 4550.0), (floorRows[0].LevelB, floorRows[0].Height));
            Assert.Equal((0.0, 4200.0), (floorRows[1].LevelB, floorRows[1].Height));
            Assert.Equal((4200.0, 3600.0), (floorRows[2].LevelB, floorRows[2].Height));
            Assert.Equal((7800.0, 3600.0), (floorRows[3].LevelB, floorRows[3].Height));
            Assert.Equal((11400.0, 3600.0), (floorRows[4].LevelB, floorRows[4].Height));
            Assert.Equal((15000.0, 3600.0), (floorRows[5].LevelB, floorRows[5].Height));
            Assert.Equal((18600.0, 3600.0), (floorRows[6].LevelB, floorRows[6].Height));
            Assert.Equal((22200.0, 3900.0), (floorRows[7].LevelB, floorRows[7].Height));

            int std2F = floorRows[2].StdFlrId;
            for (int i = 3; i <= 6; i++)
            {
                Assert.Equal(std2F, floorRows[i].StdFlrId);
            }
            Assert.NotEqual(floorRows[0].StdFlrId, floorRows[1].StdFlrId);
            Assert.NotEqual(floorRows[1].StdFlrId, std2F);
            Assert.NotEqual(floorRows[7].StdFlrId, std2F);

            // Verify mapping contains entries for all 8 natural stories
            Assert.NotNull(report.MappingPath);
            var mapping = JsonSerializer.Deserialize<YjkExportMapping>(File.ReadAllText(report.MappingPath!))!;
            Assert.Equal(8, mapping.Stories.Count);
            Assert.Equal(64, mapping.Members.Count);
            Assert.Equal(8, mapping.Areas.Count);
            Assert.Equal(Enumerable.Range(1, 8), mapping.Members.Values.Select(m => m.StoryNo).Distinct().OrderBy(x => x).ToArray());
            Assert.Equal(Enumerable.Range(1, 8), mapping.Areas.Values.Select(a => a.StoryNo).Distinct().OrderBy(x => x).ToArray());
            Assert.Equal(Enumerable.Range(1, 8), mapping.Nodes.Values.Select(n => n.StoryNo).Distinct().OrderBy(x => x).ToArray());
            // Verify non-representative 4F member maps to canonical 2F YdbId with StoryNo=5
            Assert.Equal(5, mapping.Members["B_4F_0"].StoryNo);
            Assert.Equal(mapping.Members["B_2F_0"].YdbId, mapping.Members["B_4F_0"].YdbId);
        }
        finally
        {
            string? dir = Path.GetDirectoryName(ydbPath);
            if (!string.IsNullOrEmpty(dir) && Directory.Exists(dir)) Directory.Delete(dir, true);
        }
    }

    [Fact]
    public void Export_DivergedNonRepresentativeFloor_SplitsIntoExtraStdFlrWithoutDroppingMembers()
    {
        UsmModel model = BuildEightStoryModelWithSharedStdFloors();
        // Hand-edit 4F (No=5, StdFlrNo=2) by adding a diagonal secondary beam so its topology diverges from 2F
        model.Members.Add(new UsmMember
        {
            Id = "B_4F_DIAG",
            INode = "N_4F_0",
            JNode = "N_4F_2",
            SectionId = "BM250x500",
            Role = "beam",
        });

        string ydbPath = TempYdbPath("diverged_stdflr.ydb");
        try
        {
            var report = YjkExporter.Export(model, ydbPath);

            Assert.True(report.Ok);
            Assert.Equal(8, report.StoryCount);
            Assert.Equal(20, report.ColumnCount); // 5 std floors * 4 cols
            Assert.Equal(21, report.BeamCount);   // 4 original std floors * 4 beams + 4F * 5 beams
            Assert.Equal(5, report.SlabCount);

            using var conn = new SqliteConnection(new SqliteConnectionStringBuilder { DataSource = ydbPath, Pooling = false }.ToString());
            conn.Open();

            Assert.Equal(5, CountRows(conn, "tblStdFlr"));
            Assert.Equal(8, CountRows(conn, "tblFloor"));
            Assert.Equal(20, CountRows(conn, "tblColSeg"));
            Assert.Equal(21, CountRows(conn, "tblBeamSeg"));

            var floorStdIds = new Dictionary<string, int>();
            using (var cmd = conn.CreateCommand())
            {
                cmd.CommandText = "SELECT Name, StdFlrID FROM tblFloor";
                using var r = cmd.ExecuteReader();
                while (r.Read())
                {
                    floorStdIds[r.GetString(0)] = r.GetInt32(1);
                }
            }

            // 3F, 5F, 6F still share 2F's StdFlrID, while diverged 4F got its own StdFlrID
            Assert.Equal(floorStdIds["2F"], floorStdIds["3F"]);
            Assert.Equal(floorStdIds["2F"], floorStdIds["5F"]);
            Assert.Equal(floorStdIds["2F"], floorStdIds["6F"]);
            Assert.NotEqual(floorStdIds["2F"], floorStdIds["4F"]);

            var mapping = JsonSerializer.Deserialize<YjkExportMapping>(File.ReadAllText(report.MappingPath!))!;
            Assert.Equal(65, mapping.Members.Count);
            Assert.True(mapping.Members.ContainsKey("B_4F_DIAG"));
            Assert.Equal(5, mapping.Members["B_4F_DIAG"].StoryNo);
            Assert.NotEqual(mapping.Members["B_2F_0"].YdbId, mapping.Members["B_4F_0"].YdbId);
        }
        finally
        {
            string? dir = Path.GetDirectoryName(ydbPath);
            if (!string.IsNullOrEmpty(dir) && Directory.Exists(dir)) Directory.Delete(dir, true);
        }
    }
}
