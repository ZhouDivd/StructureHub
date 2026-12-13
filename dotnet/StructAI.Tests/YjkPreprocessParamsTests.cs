using Microsoft.Data.Sqlite;
using StructAI.Core;
using StructAI.Yjk;
using Xunit;

namespace StructAI.Tests;

public class YjkPreprocessParamsTests
{
    [Fact]
    public void ApplyToYdb_OverridesProjectAndStdFlrParameters()
    {
        string tempDir = Path.Combine(Path.GetTempPath(), $"structai_yjk_pre_{Guid.NewGuid():N}");
        Directory.CreateDirectory(tempDir);
        try
        {
            string ydbPath = Path.Combine(tempDir, "model.ydb");
            UsmModel model = SampleBuilder.CreateThreeStoryRcFrame();
            YjkExporter.Export(model, ydbPath, new YdbExportOptions());

            string jsonPath = Path.Combine(tempDir, "params.json");
            File.WriteAllText(jsonPath, """
                {
                  "basement_floors": 1,
                  "fixed_story_no": 1,
                  "rigid_diaphragm": true,
                  "seismic_group": 2,
                  "modal_count": 15,
                  "damping_mode": 32502,
                  "steel_damping_pct": 2.5,
                  "concrete_damping_pct": 4.5,
                  "src_damping_pct": 5.5,
                  "accidental_eccentricity": true,
                  "eccentricity_x": 0.06,
                  "eccentricity_y": 0.07,
                  "eccentricity_method": 31802,
                  "eigen_analysis_type": 32403,
                  "modal_count_auto": true,
                  "modal_mass_participation_pct": 92.0,
                  "max_modal_count": 180,
                  "bidirectional_torsion": true,
                  "auto_most_unfavorable_seismic": true,
                  "vertical_seismic_min_factor": 0.09,
                  "detailing_seismic_grade_adjust": 1,
                  "tg_s": 0.40,
                  "alpha_max": 0.08,
                  "wind_pressure_kn_m2": 0.45,
                  "concrete_unit_weight_kn_m3": 26.0,
                  "col_concrete_grade": "C35",
                  "beam_concrete_grade": "C30",
                  "main_rebar_grade": "HRB500",
                  "stirrup_rebar_grade": "HRB400",
                  "beam_cover_mm": 25,
                  "col_cover_mm": 35,
                  "structure_system": 10102,
                  "structure_material": 10302,
                  "construction_simulation": 60104,
                  "seismic_intensity": 30204,
                  "site_class": 30303,
                  "frame_seismic_grade": 70102,
                  "wind_roughness": 20103,
                  "steel_grade": 80215,
                  "rigid_diaphragm_mode": 2,
                  "basement_rigid_diaphragm": true,
                  "elastic_slab_load_method": 11802,
                  "membrane_element_type": 65702,
                  "beam_end_rigid_zone": false,
                  "col_end_rigid_zone": false,
                  "auto_multi_tower": false,
                  "multi_tower_ref_story": 3,
                  "portal_frame_2d_calc": true,
                  "consider_p_delta": true,
                  "consider_infill_wall_stiff": true,
                  "wall_vert_min_rebar_ratio_pct": 0.35,
                  "dead_gamma": 1.35,
                  "soil_m_coeff_mn_m4": 15.0,
                  "outdoor_surcharge_kn_m2": 20.0,
                  "extra_project_paras": { "549": "54902" }
                }
                """);

            var pre = YjkPreprocessParams.LoadFromFile(jsonPath);
            YjkPreprocessParams.ApplyToYdb(ydbPath, pre);

            using var conn = new SqliteConnection($"Data Source={ydbPath};Pooling=False");
            conn.Open();

            static string? QueryProjectPara(SqliteConnection c, int id)
            {
                using var cmd = c.CreateCommand();
                cmd.CommandText = "SELECT ParaVal FROM tblProjectPara WHERE ID = @id";
                cmd.Parameters.AddWithValue("@id", id);
                return cmd.ExecuteScalar()?.ToString();
            }

            static string? QueryStdPara(SqliteConnection c, int kind)
            {
                using var cmd = c.CreateCommand();
                cmd.CommandText = "SELECT ParaVal FROM tblStdFlrPara WHERE Kind = @kd LIMIT 1";
                cmd.Parameters.AddWithValue("@kd", kind);
                return cmd.ExecuteScalar()?.ToString();
            }

            Assert.Equal("1", QueryProjectPara(conn, 104));
            Assert.Equal("1", QueryProjectPara(conn, 105));
            Assert.Equal("60301", QueryProjectPara(conn, 603));
            Assert.Equal("10102", QueryProjectPara(conn, 101));
            Assert.Equal("10302", QueryProjectPara(conn, 103));
            Assert.Equal("60104", QueryProjectPara(conn, 601));
            Assert.Equal("30204", QueryProjectPara(conn, 302));
            Assert.Equal("30303", QueryProjectPara(conn, 303));
            Assert.Equal("70102", QueryProjectPara(conn, 701));
            Assert.Equal("20103", QueryProjectPara(conn, 201));
            Assert.Equal("80215", QueryProjectPara(conn, 802));
            Assert.Equal("0.35", QueryProjectPara(conn, 819));
            Assert.Equal("1.35", QueryProjectPara(conn, 902));
            Assert.Equal("15", QueryProjectPara(conn, 1001));
            Assert.Equal("20", QueryProjectPara(conn, 1008));
            Assert.Equal("54902", QueryProjectPara(conn, 549));
            Assert.Equal("25", QueryProjectPara(conn, 709));
            Assert.Equal("35", QueryProjectPara(conn, 710));
            Assert.Equal("2", QueryProjectPara(conn, 301));
            Assert.Equal("15", QueryProjectPara(conn, 308));
            Assert.Equal("32502", QueryProjectPara(conn, 325));
            Assert.Equal("1", QueryProjectPara(conn, 304));
            Assert.Equal("0.06", QueryProjectPara(conn, 305));
            Assert.Equal("0.07", QueryProjectPara(conn, 306));
            Assert.Equal("31802", QueryProjectPara(conn, 318));
            Assert.Equal("32403", QueryProjectPara(conn, 324));
            Assert.Equal("1", QueryProjectPara(conn, 319));
            Assert.Equal("92", QueryProjectPara(conn, 321));
            Assert.Equal("180", QueryProjectPara(conn, 323));
            Assert.Equal("1", QueryProjectPara(conn, 307));
            Assert.Equal("1", QueryProjectPara(conn, 317));
            Assert.Equal("0.09", QueryProjectPara(conn, 320));
            Assert.Equal("1", QueryProjectPara(conn, 704));

            using (var dampCmd = conn.CreateCommand())
            {
                dampCmd.CommandText = "SELECT ParaVal FROM tblProjectPara WHERE ID = 330";
                var blob = (byte[]?)dampCmd.ExecuteScalar();
                Assert.NotNull(blob);
                Assert.Equal(16, blob!.Length);
                Assert.Equal(2.5f, BitConverter.ToSingle(blob, 4), 3);
                Assert.Equal(4.5f, BitConverter.ToSingle(blob, 8), 3);
                Assert.Equal(5.5f, BitConverter.ToSingle(blob, 12), 3);
            }
            Assert.Equal("0.4", QueryProjectPara(conn, 312));
            Assert.Equal("0.08", QueryProjectPara(conn, 313));
            Assert.Equal("0.45", QueryProjectPara(conn, 202));
            Assert.Equal("26", QueryProjectPara(conn, 801));
            Assert.Equal("11802", QueryProjectPara(conn, 118));
            Assert.Equal("65702", QueryProjectPara(conn, 657));
            Assert.Equal("0", QueryProjectPara(conn, 609));
            Assert.Equal("0", QueryProjectPara(conn, 650));
            Assert.Equal("0", QueryProjectPara(conn, 626));
            Assert.Equal("3", QueryProjectPara(conn, 634));
            Assert.Equal("1", QueryProjectPara(conn, 638));
            Assert.Equal("1", QueryProjectPara(conn, 685));
            Assert.Equal("1", QueryProjectPara(conn, 608));
            Assert.Equal("1", QueryProjectPara(conn, 680));
            Assert.Equal("1", QueryProjectPara(conn, 605));
            Assert.Equal("1", QueryProjectPara(conn, 637));

            Assert.Equal("350", QueryStdPara(conn, 4));
            Assert.Equal("300", QueryStdPara(conn, 5));
            Assert.Equal("4", QueryStdPara(conn, 7));
            Assert.Equal("4", QueryStdPara(conn, 8));
            Assert.Equal("3", QueryStdPara(conn, 16));
            Assert.Equal("25", QueryStdPara(conn, 3));
            Assert.Equal("35", QueryStdPara(conn, 14));

            using var propCmd = conn.CreateCommand();
            propCmd.CommandText = "SELECT ShapeVal FROM tblProperty WHERE Name = 'hntdj' AND Type = 11 LIMIT 1";
            Assert.Equal("#C35", propCmd.ExecuteScalar()?.ToString());
        }
        finally
        {
            if (Directory.Exists(tempDir))
            {
                Directory.Delete(tempDir, recursive: true);
            }
        }
    }
}
