using System.Globalization;
using System.Text.Json;
using System.Text.Json.Serialization;
using Microsoft.Data.Sqlite;

namespace StructAI.Yjk;

public sealed class YjkPreprocessParams
{
    private static readonly JsonSerializerOptions ReadOptions = new()
    {
        PropertyNameCaseInsensitive = true,
    };

    // 1. General & analysis controls
    [JsonPropertyName("structure_system")]
    public int StructureSystem { get; set; } = 10101;

    [JsonPropertyName("structure_material")]
    public int StructureMaterial { get; set; } = 10301;

    [JsonPropertyName("construction_simulation")]
    public int ConstructionSimulation { get; set; } = 60103;

    [JsonPropertyName("construction_load_step")]
    public double ConstructionLoadStep { get; set; } = 1.0;

    [JsonPropertyName("basement_floors")]
    public int BasementFloors { get; set; }

    [JsonPropertyName("fixed_story_no")]
    public int FixedStoryNo { get; set; }

    [JsonPropertyName("podium_floors")]
    public int PodiumFloors { get; set; }

    [JsonPropertyName("transfer_story_no")]
    public int TransferStoryNo { get; set; }

    [JsonPropertyName("strengthened_story_no")]
    public int StrengthenedStoryNo { get; set; }

    [JsonPropertyName("base_connect_max_elev_m")]
    public double? BaseConnectMaxElevM { get; set; }

    [JsonPropertyName("calc_wind_load")]
    public bool CalcWindLoad { get; set; } = true;

    [JsonPropertyName("calc_seismic_action")]
    public bool CalcSeismicAction { get; set; } = true;

    [JsonPropertyName("rigid_diaphragm")]
    public bool RigidDiaphragm { get; set; }

    [JsonPropertyName("rigid_diaphragm_mode")]
    public int RigidDiaphragmMode { get; set; } = 2;

    [JsonPropertyName("basement_rigid_diaphragm")]
    public bool BasementRigidDiaphragm { get; set; }

    [JsonPropertyName("use_general_code")]
    public bool UseGeneralCode { get; set; } = true;

    [JsonPropertyName("use_gb50010_2024")]
    public bool UseGb50010_2024 { get; set; } = true;

    [JsonPropertyName("horiz_force_angle_deg")]
    public double HorizForceAngleDeg { get; set; }

    [JsonPropertyName("coupling_beam_span_height_ratio")]
    public double CouplingBeamSpanHeightRatio { get; set; } = 4.0;

    [JsonPropertyName("coupling_beam_conc_same_as_wall")]
    public bool CouplingBeamConcSameAsWall { get; set; } = true;

    [JsonPropertyName("wall_mesh_size_m")]
    public double WallMeshSizeM { get; set; } = 1.0;

    [JsonPropertyName("slab_mesh_size_m")]
    public double SlabMeshSizeM { get; set; } = 1.0;

    [JsonPropertyName("short_wall_auto_mesh")]
    public bool ShortWallAutoMesh { get; set; } = true;

    [JsonPropertyName("elastic_slab_load_method")]
    public int ElasticSlabLoadMethod { get; set; } = 11801;

    [JsonPropertyName("membrane_element_type")]
    public int MembraneElementType { get; set; } = 65701;

    [JsonPropertyName("beam_end_rigid_zone")]
    public bool BeamEndRigidZone { get; set; } = true;

    [JsonPropertyName("col_end_rigid_zone")]
    public bool ColEndRigidZone { get; set; } = true;

    [JsonPropertyName("mid_span_node_slave")]
    public bool MidSpanNodeSlave { get; set; }

    [JsonPropertyName("beam_elastic_slab_compat")]
    public bool BeamElasticSlabCompat { get; set; }

    [JsonPropertyName("elastic_slab_beam_offset")]
    public bool ElasticSlabBeamOffset { get; set; }

    [JsonPropertyName("auto_multi_tower")]
    public bool AutoMultiTower { get; set; } = true;

    [JsonPropertyName("multi_tower_ignore_basement")]
    public bool MultiTowerIgnoreBasement { get; set; }

    [JsonPropertyName("multi_tower_ref_story")]
    public int MultiTowerRefStory { get; set; }

    [JsonPropertyName("calc_hollow_slab")]
    public bool CalcHollowSlab { get; set; }

    [JsonPropertyName("calc_unreduced_coupling_disp")]
    public bool CalcUnreducedCouplingDisp { get; set; }

    [JsonPropertyName("output_node_disp")]
    public bool OutputNodeDisp { get; set; }

    [JsonPropertyName("deduct_beam_wall_col_overlap_wt")]
    public bool DeductBeamWallColOverlapWt { get; set; } = true;

    [JsonPropertyName("deduct_slab_beam_wall_overlap_wt")]
    public bool DeductSlabBeamWallOverlapWt { get; set; }

    [JsonPropertyName("seismic_force_all_elastic_slab6")]
    public bool SeismicForceAllElasticSlab6 { get; set; }

    [JsonPropertyName("portal_frame_2d_calc")]
    public bool PortalFrame2dCalc { get; set; }

    [JsonPropertyName("consider_p_delta")]
    public bool ConsiderPDelta { get; set; }

    [JsonPropertyName("p_delta_dead_gamma")]
    public double PDeltaDeadGamma { get; set; } = 1.30;

    [JsonPropertyName("p_delta_live_gamma")]
    public double PDeltaLiveGamma { get; set; } = 1.50;

    [JsonPropertyName("consider_infill_wall_stiff")]
    public bool ConsiderInfillWallStiff { get; set; }

    [JsonPropertyName("consider_stair_stiff")]
    public bool ConsiderStairStiff { get; set; }

    [JsonPropertyName("solver_load_steps")]
    public int SolverLoadSteps { get; set; } = 10;

    [JsonPropertyName("solver_max_iterations")]
    public int SolverMaxIterations { get; set; } = 30;

    [JsonPropertyName("solver_disp_tol")]
    public double SolverDispTol { get; set; } = 0.001;

    [JsonPropertyName("solver_force_tol")]
    public double SolverForceTol { get; set; } = 0.001;

    // 2. Seismic & seismic grades
    [JsonPropertyName("seismic_intensity")]
    public int SeismicIntensity { get; set; } = 30201;

    [JsonPropertyName("seismic_group")]
    public int SeismicGroup { get; set; } = 1;

    [JsonPropertyName("site_class")]
    public int SiteClass { get; set; } = 30302;

    [JsonPropertyName("frame_seismic_grade")]
    public int FrameSeismicGrade { get; set; } = 70103;

    [JsonPropertyName("steel_frame_seismic_grade")]
    public int SteelFrameSeismicGrade { get; set; } = 70104;

    [JsonPropertyName("wall_seismic_grade")]
    public int WallSeismicGrade { get; set; } = 70104;

    [JsonPropertyName("modal_count")]
    public int ModalCount { get; set; } = 9;

    [JsonPropertyName("eigen_analysis_type")]
    public int EigenAnalysisType { get; set; } = 32402;

    [JsonPropertyName("modal_count_auto")]
    public bool ModalCountAuto { get; set; }

    [JsonPropertyName("modal_mass_participation_pct")]
    public double ModalMassParticipationPct { get; set; } = 90.0;

    [JsonPropertyName("max_modal_count")]
    public int MaxModalCount { get; set; } = 150;

    [JsonPropertyName("live_load_mass_factor")]
    public double LiveLoadMassFactor { get; set; } = 0.50;

    [JsonPropertyName("period_reduction_factor")]
    public double PeriodReductionFactor { get; set; } = 1.00;

    [JsonPropertyName("damping_mode")]
    public int DampingMode { get; set; } = 32501;

    [JsonPropertyName("damping_ratio_pct")]
    public double DampingRatioPct { get; set; } = 5.00;

    [JsonPropertyName("steel_damping_pct")]
    public double SteelDampingPct { get; set; } = 2.00;

    [JsonPropertyName("concrete_damping_pct")]
    public double ConcreteDampingPct { get; set; } = 5.00;

    [JsonPropertyName("src_damping_pct")]
    public double SrcDampingPct { get; set; } = 5.00;

    [JsonPropertyName("tg_s")]
    public double TgS { get; set; } = 0.25;

    [JsonPropertyName("alpha_max")]
    public double AlphaMax { get; set; } = 0.04;

    [JsonPropertyName("alpha_max_rare")]
    public double AlphaMaxRare { get; set; } = 0.28;

    [JsonPropertyName("vertical_seismic_min_factor")]
    public double VerticalSeismicMinFactor { get; set; } = 0.08;

    [JsonPropertyName("accidental_eccentricity")]
    public bool AccidentalEccentricity { get; set; }

    [JsonPropertyName("eccentricity_x")]
    public double EccentricityX { get; set; } = 0.05;

    [JsonPropertyName("eccentricity_y")]
    public double EccentricityY { get; set; } = 0.05;

    [JsonPropertyName("eccentricity_method")]
    public int EccentricityMethod { get; set; } = 31801;

    [JsonPropertyName("bidirectional_torsion")]
    public bool BidirectionalTorsion { get; set; }

    [JsonPropertyName("auto_most_unfavorable_seismic")]
    public bool AutoMostUnfavorableSeismic { get; set; }

    [JsonPropertyName("oblique_seismic_angle_deg")]
    public double ObliqueSeismicAngleDeg { get; set; } = 0.0;

    [JsonPropertyName("oblique_seismic_count")]
    public int ObliqueSeismicCount { get; set; }

    [JsonPropertyName("detailing_seismic_grade_adjust")]
    public int DetailingSeismicGradeAdjust { get; set; }

    // 3. Wind & stiffness factors
    [JsonPropertyName("wind_roughness")]
    public int WindRoughness { get; set; } = 20101;

    [JsonPropertyName("wind_pressure_kn_m2")]
    public double WindPressureKnM2 { get; set; } = 0.10;

    [JsonPropertyName("wind_damping_ratio_pct")]
    public double WindDampingRatioPct { get; set; } = 5.00;

    [JsonPropertyName("struct_period_x_s")]
    public double StructPeriodXS { get; set; } = 0.20;

    [JsonPropertyName("struct_period_y_s")]
    public double StructPeriodYS { get; set; } = 0.20;

    [JsonPropertyName("wind_bearing_amp_factor")]
    public double WindBearingAmpFactor { get; set; } = 1.00;

    [JsonPropertyName("comfort_wind_pressure_kn_m2")]
    public double ComfortWindPressureKnM2 { get; set; } = 0.10;

    [JsonPropertyName("comfort_damping_ratio_pct")]
    public double ComfortDampingRatioPct { get; set; } = 2.00;

    [JsonPropertyName("along_wind_vibration")]
    public bool AlongWindVibration { get; set; } = true;

    [JsonPropertyName("auto_wind_width_depth")]
    public bool AutoWindWidthDepth { get; set; } = true;

    [JsonPropertyName("cross_wind_vibration")]
    public bool CrossWindVibration { get; set; }

    [JsonPropertyName("torsion_wind_vibration")]
    public bool TorsionWindVibration { get; set; }

    [JsonPropertyName("beam_stiff_amp_by_code")]
    public bool BeamStiffAmpByCode { get; set; } = true;

    [JsonPropertyName("mid_beam_stiff_amp_limit")]
    public double MidBeamStiffAmpLimit { get; set; } = 2.00;

    [JsonPropertyName("edge_beam_stiff_amp_limit")]
    public double EdgeBeamStiffAmpLimit { get; set; } = 1.50;

    [JsonPropertyName("wall_axial_creep_shrinkage")]
    public bool WallAxialCreepShrinkage { get; set; }

    [JsonPropertyName("wall_axial_stiff_factor")]
    public double WallAxialStiffFactor { get; set; } = 0.60;

    [JsonPropertyName("coupling_beam_stiff_factor_seismic")]
    public double CouplingBeamStiffFactorSeismic { get; set; } = 0.70;

    [JsonPropertyName("coupling_beam_stiff_factor_wind")]
    public double CouplingBeamStiffFactorWind { get; set; } = 1.00;

    // 4. Design force adjustments & live load
    [JsonPropertyName("shear_weight_ratio_adjust")]
    public bool ShearWeightRatioAdjust { get; set; } = true;

    [JsonPropertyName("beam_moment_redistribution")]
    public double BeamMomentRedistribution { get; set; } = 0.85;

    [JsonPropertyName("beam_torsion_reduction")]
    public double BeamTorsionReduction { get; set; } = 0.40;

    [JsonPropertyName("rebar_overstrength_factor")]
    public double RebarOverstrengthFactor { get; set; } = 1.15;

    [JsonPropertyName("weak_story_amplification")]
    public double WeakStoryAmplification { get; set; } = 1.25;

    [JsonPropertyName("transfer_member_seismic_amp")]
    public double TransferMemberSeismicAmp { get; set; } = 1.00;

    [JsonPropertyName("brace_as_col_angle_deg")]
    public double BraceAsColAngleDeg { get; set; } = 20.0;

    [JsonPropertyName("v02_min_base_shear_ratio")]
    public double V02MinBaseShearRatio { get; set; } = 0.20;

    [JsonPropertyName("v02_max_frame_shear_mult")]
    public double V02MaxFrameShearMult { get; set; } = 1.50;

    [JsonPropertyName("frame_beam_min_mid_moment_ratio")]
    public double FrameBeamMinMidMomentRatio { get; set; } = 0.50;

    [JsonPropertyName("non_frame_beam_min_mid_moment_ratio")]
    public double NonFrameBeamMinMidMomentRatio { get; set; } = 0.33;

    [JsonPropertyName("drift_ratio_unit_threshold")]
    public double DriftRatioUnitThreshold { get; set; } = 0.0002;

    [JsonPropertyName("live_load_pattern_top_story")]
    public int LiveLoadPatternTopStory { get; set; }

    // 5. Material grades, unit weights & detailing
    [JsonPropertyName("col_concrete_grade")]
    public string ColConcreteGrade { get; set; } = "C30";

    [JsonPropertyName("beam_concrete_grade")]
    public string BeamConcreteGrade { get; set; } = "C30";

    [JsonPropertyName("wall_concrete_grade")]
    public string WallConcreteGrade { get; set; } = "C30";

    [JsonPropertyName("main_rebar_grade")]
    public string MainRebarGrade { get; set; } = "HRB400";

    [JsonPropertyName("stirrup_rebar_grade")]
    public string StirrupRebarGrade { get; set; } = "HRB400";

    [JsonPropertyName("steel_grade")]
    public int SteelGrade { get; set; } = 80202;

    [JsonPropertyName("concrete_unit_weight_kn_m3")]
    public double ConcreteUnitWeightKnM3 { get; set; } = 25.0;

    [JsonPropertyName("steel_unit_weight_kn_m3")]
    public double SteelUnitWeightKnM3 { get; set; } = 78.0;

    [JsonPropertyName("masonry_unit_weight_kn_m3")]
    public double MasonryUnitWeightKnM3 { get; set; } = 22.0;

    [JsonPropertyName("lightweight_conc_unit_weight_kn_m3")]
    public double LightweightConcUnitWeightKnM3 { get; set; } = 18.5;

    [JsonPropertyName("steel_net_gross_area_ratio")]
    public double SteelNetGrossAreaRatio { get; set; } = 0.85;

    [JsonPropertyName("beam_cover_mm")]
    public int BeamCoverMm { get; set; } = 30;

    [JsonPropertyName("col_cover_mm")]
    public int ColCoverMm { get; set; } = 40;

    [JsonPropertyName("beam_stirrup_spacing_mm")]
    public int BeamStirrupSpacingMm { get; set; } = 100;

    [JsonPropertyName("col_stirrup_spacing_mm")]
    public int ColStirrupSpacingMm { get; set; } = 100;

    [JsonPropertyName("wall_horiz_rebar_max_spacing_mm")]
    public int WallHorizRebarMaxSpacingMm { get; set; } = 200;

    [JsonPropertyName("wall_vert_min_rebar_ratio_pct")]
    public double WallVertMinRebarRatioPct { get; set; } = 0.30;

    [JsonPropertyName("wall_horiz_min_rebar_ratio_pct")]
    public double WallHorizMinRebarRatioPct { get; set; } = 0.20;

    [JsonPropertyName("flexural_axial_ratio_limit")]
    public double FlexuralAxialRatioLimit { get; set; } = 0.40;

    // 6. Load combination factors
    [JsonPropertyName("importance_factor")]
    public double ImportanceFactor { get; set; } = 1.00;

    [JsonPropertyName("dead_gamma")]
    public double DeadGamma { get; set; } = 1.30;

    [JsonPropertyName("live_gamma")]
    public double LiveGamma { get; set; } = 1.50;

    [JsonPropertyName("live_psi_c")]
    public double LivePsiC { get; set; } = 0.70;

    [JsonPropertyName("live_psi_f")]
    public double LivePsiF { get; set; } = 0.60;

    [JsonPropertyName("live_psi_q")]
    public double LivePsiQ { get; set; } = 0.50;

    [JsonPropertyName("live_service_life_factor")]
    public double LiveServiceLifeFactor { get; set; } = 1.00;

    [JsonPropertyName("wind_gamma")]
    public double WindGamma { get; set; } = 1.50;

    [JsonPropertyName("wind_psi_c")]
    public double WindPsiC { get; set; } = 0.60;

    [JsonPropertyName("wind_psi_f")]
    public double WindPsiF { get; set; } = 0.40;

    [JsonPropertyName("wind_in_seismic_comb")]
    public bool WindInSeismicComb { get; set; }

    [JsonPropertyName("seismic_horiz_gamma")]
    public double SeismicHorizGamma { get; set; } = 1.40;

    [JsonPropertyName("gravity_gamma")]
    public double GravityGamma { get; set; } = 1.30;

    // 7. Basement & soil interaction
    [JsonPropertyName("soil_m_coeff_mn_m4")]
    public double SoilMCoeffMnM4 { get; set; } = 10.0;

    [JsonPropertyName("basement_ext_wall_cover_mm")]
    public int BasementExtWallCoverMm { get; set; } = 35;

    [JsonPropertyName("basement_no_soil_floors")]
    public int BasementNoSoilFloors { get; set; }

    [JsonPropertyName("backfill_unit_weight_kn_m3")]
    public double BackfillUnitWeightKnM3 { get; set; } = 18.0;

    [JsonPropertyName("backfill_lateral_coeff")]
    public double BackfillLateralCoeff { get; set; } = 0.50;

    [JsonPropertyName("outdoor_ground_elev_m")]
    public double OutdoorGroundElevM { get; set; } = -0.35;

    [JsonPropertyName("groundwater_elev_m")]
    public double GroundwaterElevM { get; set; } = -2.00;

    [JsonPropertyName("outdoor_surcharge_kn_m2")]
    public double OutdoorSurchargeKnM2 { get; set; } = 10.0;

    // 8. Advanced raw overrides
    [JsonPropertyName("extra_project_paras")]
    public Dictionary<int, string>? ExtraProjectParas { get; set; }

    [JsonPropertyName("extra_std_flr_paras")]
    public Dictionary<int, string>? ExtraStdFlrParas { get; set; }

    public static YjkPreprocessParams LoadFromFile(string jsonPath)
    {
        string raw = File.ReadAllText(jsonPath);
        return JsonSerializer.Deserialize<YjkPreprocessParams>(raw, ReadOptions)
            ?? new YjkPreprocessParams();
    }

    public static int ParseConcreteCodeTimes10(string? grade, int fallback = 300)
    {
        if (string.IsNullOrWhiteSpace(grade)) return fallback;
        string s = grade.Trim().ToUpperInvariant().TrimStart('#', 'C');
        return int.TryParse(s, NumberStyles.Integer, CultureInfo.InvariantCulture, out int val) && val >= 15 && val <= 100
            ? val * 10
            : fallback;
    }

    public static string NormalizeConcreteTag(string? grade, string fallback = "C30")
    {
        if (string.IsNullOrWhiteSpace(grade)) return fallback;
        string s = grade.Trim().ToUpperInvariant().TrimStart('#');
        if (!s.StartsWith('C') && int.TryParse(s, NumberStyles.Integer, CultureInfo.InvariantCulture, out _))
        {
            s = "C" + s;
        }
        return s.StartsWith('C') ? s : fallback;
    }

    public static int ResolveRebarEnum(string? grade, int fallback = 3)
    {
        if (string.IsNullOrWhiteSpace(grade)) return fallback;
        return grade.Trim().ToUpperInvariant() switch
        {
            "HPB235" or "235" => 1,
            "HPB300" => 1,
            "HRB335" or "300" => 2,
            "HRB400" or "360" or "400" => 3,
            "HRB500" or "435" or "500" => 4,
            _ => fallback,
        };
    }

    public static void ApplyToYdb(string ydbPath, YjkPreprocessParams p)
    {
        using var conn = new SqliteConnection($"Data Source={ydbPath};Pooling=False");
        conn.Open();
        using var tx = conn.BeginTransaction();

        static void UpsertProjectPara(SqliteConnection c, SqliteTransaction t, int id, string val)
        {
            using var cmd = c.CreateCommand();
            cmd.Transaction = t;
            cmd.CommandText = "INSERT OR REPLACE INTO tblProjectPara (ID, ParaVal) VALUES (@id, @val)";
            cmd.Parameters.AddWithValue("@id", id);
            cmd.Parameters.AddWithValue("@val", val);
            cmd.ExecuteNonQuery();
        }

        static void UpsertProjectParaBlob(SqliteConnection c, SqliteTransaction t, int id, byte[] val)
        {
            using var cmd = c.CreateCommand();
            cmd.Transaction = t;
            cmd.CommandText = "INSERT OR REPLACE INTO tblProjectPara (ID, ParaVal) VALUES (@id, @val)";
            cmd.Parameters.AddWithValue("@id", id);
            cmd.Parameters.AddWithValue("@val", val);
            cmd.ExecuteNonQuery();
        }

        static byte[] PackFloat4Blob(double f0, double f1, double f2, double f3)
        {
            byte[] buf = new byte[16];
            BitConverter.TryWriteBytes(buf.AsSpan(0, 4), (float)f0);
            BitConverter.TryWriteBytes(buf.AsSpan(4, 4), (float)f1);
            BitConverter.TryWriteBytes(buf.AsSpan(8, 4), (float)f2);
            BitConverter.TryWriteBytes(buf.AsSpan(12, 4), (float)f3);
            return buf;
        }

        static void UpsertStdFlrParaAll(SqliteConnection c, SqliteTransaction t, int kind, string val)
        {
            using var cmd = c.CreateCommand();
            cmd.Transaction = t;
            cmd.CommandText = "UPDATE tblStdFlrPara SET ParaVal = @val WHERE Kind = @kd";
            cmd.Parameters.AddWithValue("@val", val);
            cmd.Parameters.AddWithValue("@kd", kind);
            cmd.ExecuteNonQuery();
        }

        static string F(double v) => v.ToString("0.######", CultureInfo.InvariantCulture);
        static string I(int v) => v.ToString(CultureInfo.InvariantCulture);
        static string B(bool v) => v ? "1" : "0";

        // 1. General & analysis controls
        UpsertProjectPara(conn, tx, 101, I(p.StructureSystem));
        UpsertProjectPara(conn, tx, 103, I(p.StructureMaterial));
        UpsertProjectPara(conn, tx, 601, I(p.ConstructionSimulation));
        UpsertProjectPara(conn, tx, 128, F(p.ConstructionLoadStep));
        UpsertProjectPara(conn, tx, 104, I(p.BasementFloors));
        UpsertProjectPara(conn, tx, 105, I(p.FixedStoryNo));
        UpsertProjectPara(conn, tx, 106, I(p.PodiumFloors));
        UpsertProjectPara(conn, tx, 107, I(p.TransferStoryNo));
        UpsertProjectPara(conn, tx, 108, I(p.StrengthenedStoryNo));
        if (p.BaseConnectMaxElevM.HasValue)
        {
            UpsertProjectPara(conn, tx, 109, F(p.BaseConnectMaxElevM.Value));
        }
        UpsertProjectPara(conn, tx, 119, B(p.CouplingBeamConcSameAsWall));
        UpsertProjectPara(conn, tx, 120, B(p.CalcSeismicAction));
        UpsertProjectPara(conn, tx, 126, B(p.UseGeneralCode));
        UpsertProjectPara(conn, tx, 131, B(p.UseGb50010_2024));
        UpsertProjectPara(conn, tx, 603, p.RigidDiaphragm ? "60301" : "60302");
        int rigidMode = p.RigidDiaphragm ? 1 : Math.Clamp(p.RigidDiaphragmMode, 0, 2);
        UpsertProjectPara(conn, tx, 606, I(rigidMode));
        UpsertProjectPara(conn, tx, 638, B(p.BasementRigidDiaphragm));
        UpsertProjectPara(conn, tx, 622, F(p.HorizForceAngleDeg));
        UpsertProjectPara(conn, tx, 629, F(p.CouplingBeamSpanHeightRatio));
        UpsertProjectPara(conn, tx, 605, F(p.WallMeshSizeM));
        UpsertProjectPara(conn, tx, 637, F(p.SlabMeshSizeM));
        UpsertProjectPara(conn, tx, 640, B(p.ShortWallAutoMesh));
        UpsertProjectPara(conn, tx, 118, I(p.ElasticSlabLoadMethod));
        UpsertProjectPara(conn, tx, 657, I(p.MembraneElementType));
        UpsertProjectPara(conn, tx, 609, B(p.BeamEndRigidZone));
        UpsertProjectPara(conn, tx, 650, B(p.ColEndRigidZone));
        UpsertProjectPara(conn, tx, 639, B(p.MidSpanNodeSlave));
        UpsertProjectPara(conn, tx, 646, B(p.BeamElasticSlabCompat));
        UpsertProjectPara(conn, tx, 649, B(p.ElasticSlabBeamOffset));
        UpsertProjectPara(conn, tx, 626, B(p.AutoMultiTower));
        UpsertProjectPara(conn, tx, 636, B(p.MultiTowerIgnoreBasement));
        UpsertProjectPara(conn, tx, 634, I(Math.Max(0, p.MultiTowerRefStory)));
        UpsertProjectPara(conn, tx, 645, B(p.CalcHollowSlab));
        UpsertProjectPara(conn, tx, 643, B(p.CalcUnreducedCouplingDisp));
        UpsertProjectPara(conn, tx, 624, B(p.OutputNodeDisp));
        UpsertProjectPara(conn, tx, 651, B(p.DeductBeamWallColOverlapWt));
        UpsertProjectPara(conn, tx, 659, B(p.DeductSlabBeamWallOverlapWt));
        UpsertProjectPara(conn, tx, 660, B(p.SeismicForceAllElasticSlab6));
        UpsertProjectPara(conn, tx, 685, B(p.PortalFrame2dCalc));
        UpsertProjectPara(conn, tx, 608, B(p.ConsiderPDelta));
        UpsertProjectPara(conn, tx, 652, F(p.PDeltaDeadGamma));
        UpsertProjectPara(conn, tx, 653, F(p.PDeltaLiveGamma));
        UpsertProjectPara(conn, tx, 680, B(p.ConsiderInfillWallStiff));
        UpsertProjectPara(conn, tx, 641, B(p.ConsiderStairStiff));
        UpsertProjectPara(conn, tx, 688, I(Math.Max(1, p.SolverLoadSteps)));
        UpsertProjectPara(conn, tx, 683, I(Math.Max(1, p.SolverMaxIterations)));
        UpsertProjectPara(conn, tx, 682, F(p.SolverDispTol));
        UpsertProjectPara(conn, tx, 684, F(p.SolverForceTol));

        // 2. Seismic & seismic grades
        UpsertProjectPara(conn, tx, 302, I(p.SeismicIntensity));
        UpsertProjectPara(conn, tx, 301, I(Math.Clamp(p.SeismicGroup, 1, 3)));
        UpsertProjectPara(conn, tx, 303, I(p.SiteClass));
        UpsertProjectPara(conn, tx, 701, I(p.FrameSeismicGrade));
        UpsertProjectPara(conn, tx, 702, I(p.SteelFrameSeismicGrade));
        UpsertProjectPara(conn, tx, 703, I(p.WallSeismicGrade));
        UpsertProjectPara(conn, tx, 704, I(Math.Clamp(p.DetailingSeismicGradeAdjust, 0, 1)));
        UpsertProjectPara(conn, tx, 308, I(Math.Max(1, p.ModalCount)));
        UpsertProjectPara(conn, tx, 324, I(p.EigenAnalysisType));
        UpsertProjectPara(conn, tx, 319, B(p.ModalCountAuto));
        UpsertProjectPara(conn, tx, 321, F(p.ModalMassParticipationPct));
        UpsertProjectPara(conn, tx, 323, I(Math.Max(3, p.MaxModalCount)));
        UpsertProjectPara(conn, tx, 309, F(p.LiveLoadMassFactor));
        UpsertProjectPara(conn, tx, 310, F(p.PeriodReductionFactor));
        UpsertProjectPara(conn, tx, 325, I(p.DampingMode));
        UpsertProjectPara(conn, tx, 311, F(p.DampingRatioPct));
        UpsertProjectParaBlob(
            conn,
            tx,
            330,
            PackFloat4Blob(3.0, p.SteelDampingPct, p.ConcreteDampingPct, p.SrcDampingPct));
        UpsertProjectPara(conn, tx, 312, F(p.TgS));
        UpsertProjectPara(conn, tx, 313, F(p.AlphaMax));
        UpsertProjectPara(conn, tx, 314, F(p.AlphaMaxRare));
        UpsertProjectPara(conn, tx, 320, F(p.VerticalSeismicMinFactor));
        UpsertProjectPara(conn, tx, 304, B(p.AccidentalEccentricity));
        UpsertProjectPara(conn, tx, 305, F(p.EccentricityX));
        UpsertProjectPara(conn, tx, 306, F(p.EccentricityY));
        UpsertProjectPara(conn, tx, 318, I(p.EccentricityMethod));
        UpsertProjectPara(conn, tx, 307, B(p.BidirectionalTorsion));
        UpsertProjectPara(conn, tx, 317, B(p.AutoMostUnfavorableSeismic));
        UpsertProjectPara(conn, tx, 322, F(p.ObliqueSeismicAngleDeg));
        UpsertProjectPara(conn, tx, 315, I(Math.Max(0, p.ObliqueSeismicCount)));

        // 3. Wind & stiffness factors
        UpsertProjectPara(conn, tx, 201, I(p.WindRoughness));
        UpsertProjectPara(conn, tx, 202, F(p.WindPressureKnM2));
        UpsertProjectPara(conn, tx, 205, F(p.WindDampingRatioPct));
        UpsertProjectPara(conn, tx, 203, F(p.StructPeriodXS));
        UpsertProjectPara(conn, tx, 204, F(p.StructPeriodYS));
        UpsertProjectPara(conn, tx, 255, F(p.WindBearingAmpFactor));
        UpsertProjectPara(conn, tx, 219, F(p.ComfortWindPressureKnM2));
        UpsertProjectPara(conn, tx, 220, F(p.ComfortDampingRatioPct));
        UpsertProjectPara(conn, tx, 206, B(p.AlongWindVibration));
        UpsertProjectPara(conn, tx, 272, B(p.AutoWindWidthDepth));
        UpsertProjectPara(conn, tx, 273, B(p.CrossWindVibration));
        UpsertProjectPara(conn, tx, 274, B(p.TorsionWindVibration));
        UpsertProjectPara(conn, tx, 630, B(p.BeamStiffAmpByCode));
        UpsertProjectPara(conn, tx, 631, F(p.MidBeamStiffAmpLimit));
        UpsertProjectPara(conn, tx, 663, F(p.EdgeBeamStiffAmpLimit));
        UpsertProjectPara(conn, tx, 122, B(p.WallAxialCreepShrinkage));
        UpsertProjectPara(conn, tx, 123, F(p.WallAxialStiffFactor));
        UpsertProjectPara(conn, tx, 610, F(p.CouplingBeamStiffFactorSeismic));
        UpsertProjectPara(conn, tx, 611, F(p.CouplingBeamStiffFactorWind));

        // 4. Design force adjustments & live load
        UpsertProjectPara(conn, tx, 564, B(p.ShearWeightRatioAdjust));
        UpsertProjectPara(conn, tx, 501, F(p.BeamMomentRedistribution));
        UpsertProjectPara(conn, tx, 503, F(p.BeamTorsionReduction));
        UpsertProjectPara(conn, tx, 508, F(p.RebarOverstrengthFactor));
        UpsertProjectPara(conn, tx, 512, F(p.WeakStoryAmplification));
        UpsertProjectPara(conn, tx, 513, F(p.TransferMemberSeismicAmp));
        UpsertProjectPara(conn, tx, 530, F(p.BraceAsColAngleDeg));
        UpsertProjectPara(conn, tx, 533, F(p.V02MinBaseShearRatio));
        UpsertProjectPara(conn, tx, 534, F(p.V02MaxFrameShearMult));
        UpsertProjectPara(conn, tx, 539, F(p.FrameBeamMinMidMomentRatio));
        UpsertProjectPara(conn, tx, 540, F(p.NonFrameBeamMinMidMomentRatio));
        UpsertProjectPara(conn, tx, 541, F(p.DriftRatioUnitThreshold));
        UpsertProjectPara(conn, tx, 403, I(Math.Max(0, p.LiveLoadPatternTopStory)));

        // 5. Material grades, unit weights & detailing
        UpsertProjectPara(conn, tx, 802, I(p.SteelGrade));
        UpsertProjectPara(conn, tx, 801, F(p.ConcreteUnitWeightKnM3));
        UpsertProjectPara(conn, tx, 803, F(p.SteelUnitWeightKnM3));
        UpsertProjectPara(conn, tx, 804, F(p.MasonryUnitWeightKnM3));
        UpsertProjectPara(conn, tx, 805, F(p.LightweightConcUnitWeightKnM3));
        UpsertProjectPara(conn, tx, 807, F(p.SteelNetGrossAreaRatio));
        UpsertProjectPara(conn, tx, 709, I(Math.Max(10, p.BeamCoverMm)));
        UpsertProjectPara(conn, tx, 710, I(Math.Max(10, p.ColCoverMm)));
        UpsertProjectPara(conn, tx, 816, I(Math.Max(50, p.BeamStirrupSpacingMm)));
        UpsertProjectPara(conn, tx, 817, I(Math.Max(50, p.ColStirrupSpacingMm)));
        UpsertProjectPara(conn, tx, 818, I(Math.Max(50, p.WallHorizRebarMaxSpacingMm)));
        UpsertProjectPara(conn, tx, 819, F(p.WallVertMinRebarRatioPct));
        UpsertProjectPara(conn, tx, 829, F(p.WallHorizMinRebarRatioPct));
        UpsertProjectPara(conn, tx, 730, F(p.FlexuralAxialRatioLimit));

        // 6. Load combination factors
        UpsertProjectPara(conn, tx, 901, F(p.ImportanceFactor));
        UpsertProjectPara(conn, tx, 902, F(p.DeadGamma));
        UpsertProjectPara(conn, tx, 903, F(p.LiveGamma));
        UpsertProjectPara(conn, tx, 904, F(p.LivePsiC));
        UpsertProjectPara(conn, tx, 928, F(p.LivePsiF));
        UpsertProjectPara(conn, tx, 929, F(p.LivePsiQ));
        UpsertProjectPara(conn, tx, 905, F(p.LiveServiceLifeFactor));
        UpsertProjectPara(conn, tx, 906, F(p.WindGamma));
        UpsertProjectPara(conn, tx, 907, F(p.WindPsiC));
        UpsertProjectPara(conn, tx, 933, F(p.WindPsiF));
        UpsertProjectPara(conn, tx, 908, B(p.WindInSeismicComb));
        UpsertProjectPara(conn, tx, 909, F(p.SeismicHorizGamma));
        UpsertProjectPara(conn, tx, 971, F(p.GravityGamma));

        // 7. Basement & soil interaction
        UpsertProjectPara(conn, tx, 1001, F(p.SoilMCoeffMnM4));
        UpsertProjectPara(conn, tx, 1002, I(Math.Max(10, p.BasementExtWallCoverMm)));
        UpsertProjectPara(conn, tx, 1003, I(Math.Max(0, p.BasementNoSoilFloors)));
        UpsertProjectPara(conn, tx, 1004, F(p.BackfillUnitWeightKnM3));
        UpsertProjectPara(conn, tx, 1006, F(p.BackfillLateralCoeff));
        UpsertProjectPara(conn, tx, 1005, F(p.OutdoorGroundElevM));
        UpsertProjectPara(conn, tx, 1007, F(p.GroundwaterElevM));
        UpsertProjectPara(conn, tx, 1008, F(p.OutdoorSurchargeKnM2));

        if (p.ExtraProjectParas != null)
        {
            foreach (var kv in p.ExtraProjectParas)
            {
                UpsertProjectPara(conn, tx, kv.Key, kv.Value);
            }
        }

        // Story-level concrete / rebar / cover defaults (tblStdFlrPara)
        int colConc = ParseConcreteCodeTimes10(p.ColConcreteGrade, 300);
        int beamConc = ParseConcreteCodeTimes10(p.BeamConcreteGrade, 300);
        int wallConc = ParseConcreteCodeTimes10(p.WallConcreteGrade, 300);
        int mainRebar = ResolveRebarEnum(p.MainRebarGrade, 3);
        int stirrupRebar = ResolveRebarEnum(p.StirrupRebarGrade, 3);

        UpsertStdFlrParaAll(conn, tx, 0, I(Math.Max(15, beamConc / 10)));
        UpsertStdFlrParaAll(conn, tx, 3, I(Math.Max(10, p.BeamCoverMm)));
        UpsertStdFlrParaAll(conn, tx, 4, I(colConc));
        UpsertStdFlrParaAll(conn, tx, 5, I(beamConc));
        UpsertStdFlrParaAll(conn, tx, 7, I(mainRebar));
        UpsertStdFlrParaAll(conn, tx, 8, I(mainRebar));
        UpsertStdFlrParaAll(conn, tx, 12, I(mainRebar));
        UpsertStdFlrParaAll(conn, tx, 14, I(Math.Max(10, p.ColCoverMm)));
        UpsertStdFlrParaAll(conn, tx, 15, I(wallConc));
        UpsertStdFlrParaAll(conn, tx, 16, I(stirrupRebar));
        UpsertStdFlrParaAll(conn, tx, 17, I(stirrupRebar));
        UpsertStdFlrParaAll(conn, tx, 18, I(stirrupRebar));
        UpsertStdFlrParaAll(conn, tx, 19, I(stirrupRebar));
        UpsertStdFlrParaAll(conn, tx, 20, I(stirrupRebar));

        if (p.ExtraStdFlrParas != null)
        {
            foreach (var kv in p.ExtraStdFlrParas)
            {
                UpsertStdFlrParaAll(conn, tx, kv.Key, kv.Value);
            }
        }

        // Keep concrete hntdj tags in tblProperty synchronized when overriding member grades
        string colTag = "#" + NormalizeConcreteTag(p.ColConcreteGrade, "C30");
        string beamTag = "#" + NormalizeConcreteTag(p.BeamConcreteGrade, "C30");
        using (var updCol = conn.CreateCommand())
        {
            updCol.Transaction = tx;
            updCol.CommandText = "UPDATE tblProperty SET ShapeVal = @val WHERE Name = 'hntdj' AND Type = 11";
            updCol.Parameters.AddWithValue("@val", colTag);
            updCol.ExecuteNonQuery();
        }
        using (var updBeam = conn.CreateCommand())
        {
            updBeam.Transaction = tx;
            updBeam.CommandText = "UPDATE tblProperty SET ShapeVal = @val WHERE Name = 'hntdj' AND Type = 12";
            updBeam.Parameters.AddWithValue("@val", beamTag);
            updBeam.ExecuteNonQuery();
        }

        tx.Commit();
    }
}
