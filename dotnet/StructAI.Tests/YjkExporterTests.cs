using Microsoft.Data.Sqlite;
using StructAI.Core;
using StructAI.Yjk;
using Xunit;

namespace StructAI.Tests;

public sealed class YjkExporterTests
{
    private static string TempYdbPath(string name)
    {
        string dir = Path.Combine(Path.GetTempPath(), "structai_yjk_tests", Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        return Path.Combine(dir, name);
    }

    private static int CountRows(SqliteConnection conn, string table)
    {
        using var cmd = conn.CreateCommand();
        cmd.CommandText = $"SELECT COUNT(*) FROM {table}";
        return Convert.ToInt32(cmd.ExecuteScalar());
    }

    [Fact]
    public void Export_SixStoryWallFrame_ProducesStoriesWallsSlabsAndConcreteGrade()
    {
        UsmModel model = SampleBuilder.CreateSixStoryWallFrame();
        string ydbPath = TempYdbPath("wall_frame.ydb");
        try
        {
            YdbExportReport report = YjkExporter.Export(model, ydbPath);

            Assert.True(report.Ok);
            Assert.Equal(6, report.StoryCount);
            Assert.True(report.ColumnCount > 0);
            Assert.True(report.BeamCount > 0);
            Assert.True(report.WallCount > 0);
            Assert.True(report.SlabCount > 0);

            using var conn = new SqliteConnection(new SqliteConnectionStringBuilder { DataSource = ydbPath, Pooling = false }.ToString());
            conn.Open();

            Assert.Equal(6, CountRows(conn, "tblStdFlr"));
            Assert.Equal(6, CountRows(conn, "tblFloor"));
            Assert.Equal(report.ColumnCount, CountRows(conn, "tblColSeg"));
            Assert.Equal(report.BeamCount, CountRows(conn, "tblBeamSeg"));
            Assert.Equal(report.WallCount, CountRows(conn, "tblWallSeg"));
            Assert.Equal(report.SlabCount, CountRows(conn, "tblSlab"));
            Assert.Equal(0, CountRows(conn, "tblStairDef"));
            Assert.Equal(0, CountRows(conn, "tblStairSeg"));

            using var cmd = conn.CreateCommand();
            cmd.CommandText = "SELECT COUNT(*) FROM tblProperty WHERE Name='hntdj' AND ShapeVal='#C35'";
            Assert.True(Convert.ToInt32(cmd.ExecuteScalar()) > 0);
        }
        finally
        {
            string? dir = Path.GetDirectoryName(ydbPath);
            if (!string.IsNullOrEmpty(dir) && Directory.Exists(dir)) Directory.Delete(dir, true);
        }
    }

    [Fact]
    public void Export_SpaceGrid_WritesBracesAndQ355Properties()
    {
        UsmModel model = SampleBuilder.CreateTenByTenSpaceGrid();
        string ydbPath = TempYdbPath("space_grid.ydb");
        try
        {
            YdbExportReport report = YjkExporter.Export(model, ydbPath);

            Assert.True(report.Ok);
            Assert.Equal(model.Members.Count, report.BraceCount);
            Assert.Equal(0, report.ColumnCount);

            using var conn = new SqliteConnection(new SqliteConnectionStringBuilder { DataSource = ydbPath, Pooling = false }.ToString());
            conn.Open();

            Assert.Equal(report.BraceCount, CountRows(conn, "tblBraceSeg"));
            Assert.True(CountRows(conn, "tblBraceSect") >= 1);

            using var cmd = conn.CreateCommand();
            cmd.CommandText = "SELECT COUNT(*) FROM tblProperty WHERE Name='gangh' AND ShapeVal='#Q355'";
            Assert.True(Convert.ToInt32(cmd.ExecuteScalar()) > 0);
        }
        finally
        {
            string? dir = Path.GetDirectoryName(ydbPath);
            if (!string.IsNullOrEmpty(dir) && Directory.Exists(dir)) Directory.Delete(dir, true);
        }
    }

    [Fact]
    public void Export_SteelSectionsReleasesAndEccentricity_MapsExactShapeVals()
    {
        var model = new UsmModel();
        model.Materials.Add(new UsmMaterial
        {
            Id = "S355",
            Type = "steel",
            Grade = "S355",
            E = 2.06e8,
            Nu = 0.3,
            Density = 78.5,
            Fy = 355000,
            Fc = 0,
        });
        model.Sections.Add(new UsmSection
        {
            Id = "BOX600",
            Shape = "box",
            MaterialId = "S355",
            Dims = new Dictionary<string, double> { ["b"] = 0.6, ["h"] = 0.6, ["tw"] = 0.02, ["tf"] = 0.02 },
        });
        model.Sections.Add(new UsmSection
        {
            Id = "H500",
            Shape = "i_section",
            MaterialId = "S355",
            Dims = new Dictionary<string, double> { ["h"] = 0.5, ["bf"] = 0.25, ["tw"] = 0.01, ["tf"] = 0.016 },
        });
        model.Sections.Add(new UsmSection
        {
            Id = "PIPE200",
            Shape = "pipe",
            MaterialId = "S355",
            Dims = new Dictionary<string, double> { ["od"] = 0.2, ["tw"] = 0.01 },
        });

        model.Nodes.Add(new UsmNode { Id = "N1B", Xyz = new[] { 0.0, 0.0, 0.0 } });
        model.Nodes.Add(new UsmNode { Id = "N1T", Xyz = new[] { 0.0, 0.0, 4.0 } });
        model.Nodes.Add(new UsmNode { Id = "N2B", Xyz = new[] { 6.0, 0.0, 0.0 } });
        model.Nodes.Add(new UsmNode { Id = "N2T", Xyz = new[] { 6.0, 0.0, 4.0 } });

        model.Members.Add(new UsmMember
        {
            Id = "C1",
            INode = "N1B",
            JNode = "N1T",
            SectionId = "BOX600",
            Role = "column",
        });
        model.Members.Add(new UsmMember
        {
            Id = "C2",
            INode = "N2B",
            JNode = "N2T",
            SectionId = "BOX600",
            Role = "column",
        });
        model.Members.Add(new UsmMember
        {
            Id = "B1",
            INode = "N1T",
            JNode = "N2T",
            SectionId = "H500",
            Role = "beam",
            OffsetLocal = new[] { 0.0, 0.0, 0.15 },
            ReleasesI = new[] { false, false, false, false, true, true },
            ReleasesJ = new[] { false, false, false, false, false, false },
        });
        model.Members.Add(new UsmMember
        {
            Id = "BR1",
            INode = "N1B",
            JNode = "N2T",
            SectionId = "PIPE200",
            Role = "brace",
        });

        string ydbPath = TempYdbPath("steel_props.ydb");
        try
        {
            YdbExportReport report = YjkExporter.Export(model, ydbPath);

            Assert.True(report.Ok);
            Assert.Equal(2, report.ColumnCount);
            Assert.Equal(1, report.BeamCount);
            Assert.Equal(1, report.BraceCount);
            Assert.Equal(1, report.ReleaseCount);

            using var conn = new SqliteConnection(new SqliteConnectionStringBuilder { DataSource = ydbPath, Pooling = false }.ToString());
            conn.Open();

            using (var cmd = conn.CreateCommand())
            {
                cmd.CommandText = "SELECT Kind, Mat, ShapeVal FROM tblColSect LIMIT 1";
                using var r = cmd.ExecuteReader();
                Assert.True(r.Read());
                Assert.Equal(7, r.GetInt32(0));
                Assert.Equal(5, r.GetInt32(1));
                Assert.StartsWith("7,600,600,20,20,20,20,5,", r.GetString(2));
            }

            using (var cmd = conn.CreateCommand())
            {
                cmd.CommandText = "SELECT Kind, Mat, ShapeVal FROM tblBeamSect LIMIT 1";
                using var r = cmd.ExecuteReader();
                Assert.True(r.Read());
                Assert.Equal(2, r.GetInt32(0));
                Assert.Equal(5, r.GetInt32(1));
                Assert.StartsWith("2,10,500,250,16,250,16,5,", r.GetString(2));
            }

            using (var cmd = conn.CreateCommand())
            {
                cmd.CommandText = "SELECT Kind, Mat, b, h, ShapeVal FROM tblBraceSect LIMIT 1";
                using var r = cmd.ExecuteReader();
                Assert.True(r.Read());
                Assert.Equal(8, r.GetInt32(0));
                Assert.Equal(5, r.GetInt32(1));
                Assert.Equal(200, r.GetInt32(2));
                Assert.Equal(180, r.GetInt32(3));
                Assert.StartsWith("8,200,180,5,", r.GetString(4));
            }

            Assert.Equal(24, CountRows(conn, "tblStdFlrPara"));
            using (var cmd = conn.CreateCommand())
            {
                cmd.CommandText = "SELECT ParaVal FROM tblProjectPara WHERE ID=4";
                Assert.True(Convert.ToInt32(cmd.ExecuteScalar()) >= 10);
            }

            using (var cmd = conn.CreateCommand())
            {
                cmd.CommandText = "SELECT Ecc FROM tblBeamSeg LIMIT 1";
                Assert.Equal(150, Convert.ToInt32(cmd.ExecuteScalar()));
            }

            using (var cmd = conn.CreateCommand())
            {
                cmd.CommandText = "SELECT ShapeVal FROM tblProperty WHERE Name='SpBeam' LIMIT 1";
                Assert.Equal("0,1,0,-1,0,0,-1,1.000,-1,-1,-1,-1,0", Convert.ToString(cmd.ExecuteScalar()));
            }
        }
        finally
        {
            string? dir = Path.GetDirectoryName(ydbPath);
            if (!string.IsNullOrEmpty(dir) && Directory.Exists(dir)) Directory.Delete(dir, true);
        }
    }

    [Fact]
    public void UsmStructureClassifier_DistinguishesSpaceStructuresFromBuildings()
    {
        UsmModel grid = SampleBuilder.CreateTenByTenSpaceGrid();
        UsmModel wallFrame = SampleBuilder.CreateSixStoryWallFrame();

        Assert.False(UsmStructureClassifier.HasStoryConcept(grid));
        Assert.True(UsmStructureClassifier.HasStoryConcept(wallFrame));
    }

    [Fact]
    public void Export_CurvedMultiElevationSpaceGrid_CollapsesToSingleYjkStory()
    {
        var model = new UsmModel();
        model.Materials.Add(new UsmMaterial
        {
            Id = "Q355",
            Type = "steel",
            Grade = "Q355",
            E = 2.06e8,
            Nu = 0.3,
            Density = 78.5,
            Fy = 355000,
        });
        model.Sections.Add(new UsmSection
        {
            Id = "P114x5",
            Shape = "pipe",
            MaterialId = "Q355",
            Dims = new Dictionary<string, double> { ["od"] = 0.114, ["tw"] = 0.005 },
        });

        model.Nodes.Add(new UsmNode { Id = "N1", Xyz = new[] { 0.0, 0.0, 0.0 } });
        model.Nodes.Add(new UsmNode { Id = "N2", Xyz = new[] { 6.0, 0.0, 0.6 } });
        model.Nodes.Add(new UsmNode { Id = "N3", Xyz = new[] { 12.0, 0.0, 1.3 } });
        model.Nodes.Add(new UsmNode { Id = "N4", Xyz = new[] { 3.0, 0.0, 2.4 } });
        model.Nodes.Add(new UsmNode { Id = "N5", Xyz = new[] { 9.0, 0.0, 3.1 } });

        model.Members.Add(new UsmMember { Id = "BC_1", INode = "N1", JNode = "N2", SectionId = "P114x5", Role = "beam" });
        model.Members.Add(new UsmMember { Id = "BC_2", INode = "N2", JNode = "N3", SectionId = "P114x5", Role = "beam" });
        model.Members.Add(new UsmMember { Id = "TC_1", INode = "N4", JNode = "N5", SectionId = "P114x5", Role = "beam" });
        model.Members.Add(new UsmMember { Id = "WD_1", INode = "N1", JNode = "N4", SectionId = "P114x5", Role = "brace" });
        model.Members.Add(new UsmMember { Id = "WD_2", INode = "N2", JNode = "N5", SectionId = "P114x5", Role = "brace" });

            Assert.False(UsmStructureClassifier.HasStoryConcept(model));

        string ydbPath = TempYdbPath("curved_space_grid.ydb");
        try
        {
            YdbExportReport report = YjkExporter.Export(model, ydbPath);
            Assert.True(report.Ok);
            Assert.Equal(1, report.StoryCount);
        }
        finally
        {
            string? dir = Path.GetDirectoryName(ydbPath);
            if (!string.IsNullOrEmpty(dir) && Directory.Exists(dir)) Directory.Delete(dir, true);
        }
    }

    [Fact]
    public void Export_Frame3Story_FixesUnitWeightExportsLoadsAndMapping()
    {
        UsmModel model = SampleBuilder.CreateThreeStoryRcFrame();
        string ydbPath = TempYdbPath("frame_3story_loads.ydb");
        try
        {
            YdbExportReport report = YjkExporter.Export(model, ydbPath);
            Assert.True(report.Ok);
            Assert.True(report.LoadCount > 0);
            Assert.Equal(25.0, report.ConcreteUnitWeightKnM3);
            Assert.False(string.IsNullOrWhiteSpace(report.MappingPath));
            Assert.True(File.Exists(report.MappingPath!));

            using var conn = new SqliteConnection(new SqliteConnectionStringBuilder { DataSource = ydbPath, Pooling = false }.ToString());
            conn.Open();

            using (var cmd = conn.CreateCommand())
            {
                cmd.CommandText = "SELECT ParaVal FROM tblProjectPara WHERE ID=801";
                Assert.Equal("25", Convert.ToString(cmd.ExecuteScalar()));
            }

            using (var cmd = conn.CreateCommand())
            {
                cmd.CommandText = "SELECT COUNT(*) FROM tblSlab WHERE dead > 0 AND live > 0";
                Assert.Equal(model.Areas.Count, Convert.ToInt32(cmd.ExecuteScalar()));
            }
        }
        finally
        {
            string? dir = Path.GetDirectoryName(ydbPath);
            if (!string.IsNullOrEmpty(dir) && Directory.Exists(dir)) Directory.Delete(dir, true);
        }
    }

    [Fact]
    public void Export_LineAndPointLoadsAnd3dSpaceJoints_EmitsDistinctJointsAndLoadTables()
    {
        var model = new UsmModel();
        model.Materials.Add(new UsmMaterial { Id = "S355", Type = "steel", Grade = "Q355", E = 2.06e8, Nu = 0.3, Density = 78.5 });
        model.Sections.Add(new UsmSection
        {
            Id = "PIPE140",
            Shape = "pipe",
            MaterialId = "S355",
            Dims = new Dictionary<string, double> { ["od"] = 0.14, ["tw"] = 0.006 },
        });
        model.Nodes.Add(new UsmNode { Id = "N_BOT", Xyz = new[] { 0.0, 0.0, 0.0 }, Restraint = new[] { true, true, true, false, false, false } });
        model.Nodes.Add(new UsmNode { Id = "N_TOP", Xyz = new[] { 0.0, 0.0, 2.0 } });
        model.Nodes.Add(new UsmNode { Id = "N_R", Xyz = new[] { 6.0, 0.0, 2.0 }, Restraint = new[] { true, true, true, false, false, false } });

        model.Members.Add(new UsmMember { Id = "VERT", INode = "N_BOT", JNode = "N_TOP", SectionId = "PIPE140", Role = "brace" });
        model.Members.Add(new UsmMember { Id = "CHORD", INode = "N_TOP", JNode = "N_R", SectionId = "PIPE140", Role = "beam" });
        model.LoadPatterns.Add(new UsmLoadPattern { Id = "DEAD", Type = "dead", SelfWeightFactor = 1.0 });
        model.LoadPatterns.Add(new UsmLoadPattern { Id = "LIVE", Type = "live", SelfWeightFactor = 0.0 });
        model.Loads.Line.Add(new LineLoad { MemberId = "CHORD", Pattern = "DEAD", Direction = "gravity", ValI = 12.5, ValJ = 12.5 });
        model.Loads.Point.Add(new PointLoad { NodeId = "N_TOP", Pattern = "LIVE", Forces = new[] { 0.0, 0.0, -30.0, 0.0, 0.0, 0.0 } });

        string ydbPath = TempYdbPath("space_loads.ydb");
        try
        {
            YdbExportReport report = YjkExporter.Export(model, ydbPath);
            Assert.True(report.Ok);
            Assert.Equal(3, report.JointCount);
            Assert.Equal(2, report.LoadCount);

            using var conn = new SqliteConnection(new SqliteConnectionStringBuilder { DataSource = ydbPath, Pooling = false }.ToString());
            conn.Open();
            Assert.Equal(2, CountRows(conn, "tblLoadSect"));
            Assert.Equal(2, CountRows(conn, "tblLoadSeg"));
        }
        finally
        {
            string? dir = Path.GetDirectoryName(ydbPath);
            if (!string.IsNullOrEmpty(dir) && Directory.Exists(dir)) Directory.Delete(dir, true);
        }
    }

    [Fact]
    public void Export_GlobalZLineLoad_NegatesToPositiveGravityInYdb()
    {
        var model = new UsmModel();
        model.Materials.Add(new UsmMaterial { Id = "S355", Type = "steel", Grade = "Q355", E = 206000000.0, Nu = 0.3, Fy = 355000.0, Density = 78.5 });
        model.Sections.Add(new UsmSection { Id = "H400", Shape = "i_section", MaterialId = "S355", Dims = new Dictionary<string, double> { ["h"] = 0.4, ["bf"] = 0.2, ["tw"] = 0.01, ["tf"] = 0.016 } });
        model.Nodes.Add(new UsmNode { Id = "N1", Xyz = new[] { 0.0, 0.0, 3.6 } });
        model.Nodes.Add(new UsmNode { Id = "N2", Xyz = new[] { 6.0, 0.0, 3.6 } });
        model.Members.Add(new UsmMember { Id = "B1", INode = "N1", JNode = "N2", SectionId = "H400", Role = "beam" });
        model.LoadPatterns.Add(new UsmLoadPattern { Id = "DEAD", Type = "dead", SelfWeightFactor = 1.0 });
        model.Loads.Line.Add(new LineLoad { MemberId = "B1", Pattern = "DEAD", Direction = "global_z", ValI = -12.5, ValJ = -12.5 });

        string ydbPath = TempYdbPath("global_z_line_load.ydb");
        try
        {
            YdbExportReport report = YjkExporter.Export(model, ydbPath);
            Assert.True(report.Ok);
            Assert.Equal(1, report.LoadCount);

            using var conn = new SqliteConnection(new SqliteConnectionStringBuilder { DataSource = ydbPath, Pooling = false }.ToString());
            conn.Open();
            using var cmd = conn.CreateCommand();
            cmd.CommandText = "SELECT ShapeVal FROM tblLoadSect LIMIT 1";
            string? shapeVal = cmd.ExecuteScalar()?.ToString();
            Assert.NotNull(shapeVal);
            Assert.Contains("12.500", shapeVal);
            Assert.DoesNotContain("-12.500", shapeVal);
        }
        finally
        {
            string? dir = Path.GetDirectoryName(ydbPath);
            if (!string.IsNullOrEmpty(dir) && Directory.Exists(dir)) Directory.Delete(dir, true);
        }
    }

    [Fact]
    public void Export_NegativeBaseElevation_WritesBaseConnectMaxElevInMetersNotMillimeters()
    {
        var model = new UsmModel();
        model.Materials.Add(new UsmMaterial
        {
            Id = "C35",
            Type = "concrete",
            Grade = "C35",
            E = 3.15e7,
            Nu = 0.2,
            Density = 25.0,
        });
        model.Sections.Add(new UsmSection
        {
            Id = "COL500x500",
            Shape = "rect",
            MaterialId = "C35",
            Dims = new Dictionary<string, double> { ["b"] = 0.5, ["h"] = 0.5 },
        });
        model.Sections.Add(new UsmSection
        {
            Id = "BM300x600",
            Shape = "rect",
            MaterialId = "C35",
            Dims = new Dictionary<string, double> { ["b"] = 0.3, ["h"] = 0.6 },
        });

        model.Nodes.Add(new UsmNode
        {
            Id = "N_BASE_1",
            Xyz = new[] { 0.0, 0.0, -2.0 },
            Restraint = new[] { true, true, true, true, true, true },
        });
        model.Nodes.Add(new UsmNode
        {
            Id = "N_BASE_2",
            Xyz = new[] { 6.0, 0.0, -2.0 },
            Restraint = new[] { true, true, true, true, true, true },
        });
        model.Nodes.Add(new UsmNode { Id = "N_TOP_1", Xyz = new[] { 0.0, 0.0, 9.0 } });
        model.Nodes.Add(new UsmNode { Id = "N_TOP_2", Xyz = new[] { 6.0, 0.0, 9.0 } });

        model.Members.Add(new UsmMember { Id = "C1", INode = "N_BASE_1", JNode = "N_TOP_1", SectionId = "COL500x500", Role = "column" });
        model.Members.Add(new UsmMember { Id = "C2", INode = "N_BASE_2", JNode = "N_TOP_2", SectionId = "COL500x500", Role = "column" });
        model.Members.Add(new UsmMember { Id = "B1", INode = "N_TOP_1", JNode = "N_TOP_2", SectionId = "BM300x600", Role = "beam" });

        string ydbPath = TempYdbPath("negative_base_elev.ydb");
        try
        {
            YdbExportReport report = YjkExporter.Export(model, ydbPath);
            Assert.True(report.Ok);

            using var conn = new SqliteConnection(new SqliteConnectionStringBuilder { DataSource = ydbPath, Pooling = false }.ToString());
            conn.Open();

            using (var cmd = conn.CreateCommand())
            {
                cmd.CommandText = "SELECT LevelB FROM tblFloor ORDER BY No_ LIMIT 1";
                Assert.Equal(-2000.0, Convert.ToDouble(cmd.ExecuteScalar()));
            }
            using (var cmd = conn.CreateCommand())
            {
                cmd.CommandText = "SELECT ParaVal FROM tblProjectPara WHERE ID=109";
                Assert.Equal("-2", Convert.ToString(cmd.ExecuteScalar()));
            }
        }
        finally
        {
            string? dir = Path.GetDirectoryName(ydbPath);
            if (!string.IsNullOrEmpty(dir) && Directory.Exists(dir)) Directory.Delete(dir, true);
        }
    }
}
