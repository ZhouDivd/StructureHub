using System.Globalization;
using StructAI.Core;

namespace StructAI.Cad;

/// <summary>
/// Converts parsed CAD geometry and optional layer/section rules into a lightweight
/// Rhino .3dm file (with <c>str.*</c> UserText) and/or a validated USM JSON model.
/// </summary>
public static partial class CadConverter
{
    public static CadConvertReport Convert(
        string inputPath,
        string? output3dmPath,
        string? outputUsmPath,
        CadConvertOptions? options = null)
    {
        options ??= new CadConvertOptions();
        if (string.IsNullOrWhiteSpace(output3dmPath) && string.IsNullOrWhiteSpace(outputUsmPath))
        {
            throw new ArgumentException("At least one of output3dmPath or outputUsmPath must be provided.");
        }

        string effectiveUnit = !string.IsNullOrWhiteSpace(options.UnitOverride) && options.UnitOverride != "auto"
            ? options.UnitOverride
            : (options.Mapping?.Unit ?? "auto");

        double defaultElevation = options.Mapping?.ElevationM ?? options.ElevationM;
        double defaultStoryHeight = options.Mapping?.StoryHeightM ?? options.StoryHeightM;
        double extendBeamTol = options.ExtendBeamEndsToleranceM > 0.0
            ? options.ExtendBeamEndsToleranceM
            : (options.Mapping?.ExtendBeamEndsM ?? 0.0);
        bool alignBeamsToColAxes = options.Mapping?.AlignBeamsToColumnAxes ?? options.AlignBeamsToColumnAxes;
        bool splitIntersections = options.SplitIntersections
            || (options.Mapping?.SplitIntersections ?? false)
            || extendBeamTol > 0.0;

        CadInspectReport inspect = CadDocumentReader.Inspect(inputPath, effectiveUnit, options.IncludeHidden);
        var warnings = new List<string>(inspect.Warnings);

        var rawLines = new List<RawLineElement>();
        var rawAreas = new List<RawAreaElement>();
        var rawPoints = new List<RawPointElement>();

        var sectionTexts = CadAnnotationParser.ExtractRecognizedSectionTexts(inspect.Texts, inspect.Lines, options.Mapping);
        int matchedTextSections = 0;
        int columnPolygonsExtruded = 0;

        // Track extruded column centroids to avoid duplicates across concentric polygons or stitched outlines.
        var extrudedColumnCentroids = new List<(double X, double Y)>();

        bool IsColumnRoleActive(string layer, CadLayerRule? rule)
        {
            if (rule?.DetectClosedColumns is bool explicitFlag)
            {
                return explicitFlag;
            }
            bool isCol = string.Equals(rule?.Role, "column", StringComparison.OrdinalIgnoreCase)
                || CadLayerResolver.InferRoleFromLayerName(layer, "") == "column";
            return options.DetectColumnPolygons && isCol;
        }

        // 1. Closed polygons -> either extruded column centerlines (deduplicating concentric hollow tubes) OR slab/wall areas
        var columnCandidates = new List<(CadClosedPolygonRecord Poly, CadLayerRule? Rule, double Area)>();
        foreach (CadClosedPolygonRecord poly in inspect.ClosedPolygons)
        {
            CadLayerRule? rule = CadLayerResolver.ResolveLayerRule(poly.Layer, options.Mapping);
            if (CadLayerResolver.ShouldSkipLayer(poly.Layer, rule, options.Mapping))
            {
                continue;
            }

            if (IsColumnRoleActive(poly.Layer, rule))
            {
                columnCandidates.Add((poly, rule, poly.WidthM * poly.DepthM));
                continue;
            }

            double zTop = rule?.ElevationM ?? defaultElevation;
            var userText = CadLayerResolver.BuildBaseUserText(rule, out string inferredRole);
            if (string.IsNullOrWhiteSpace(inferredRole))
            {
                inferredRole = CadLayerResolver.InferRoleFromLayerName(poly.Layer, defaultRole: "slab");
                userText["str.role"] = inferredRole;
            }
            if (rule?.ThicknessM is > 0.0 && !userText.ContainsKey("str.thickness"))
            {
                userText["str.thickness"] = rule.ThicknessM.Value.ToString(CultureInfo.InvariantCulture);
            }

            var verts = poly.Vertices.Select(v => CadLayerResolver.OffsetZIfFlat(v, zTop)).ToList();
            rawAreas.Add(new RawAreaElement(verts, userText, poly.Layer));
        }

        // Sort largest area first so outer hollow box rings pair with and consume concentric inner rings.
        var consumedInner = new HashSet<int>();
        var orderedCandidates = columnCandidates
            .Select((item, idx) => (item.Poly, item.Rule, item.Area, OrigIdx: idx))
            .OrderByDescending(x => x.Area)
            .ToList();

        for (int i = 0; i < orderedCandidates.Count; i++)
        {
            var outer = orderedCandidates[i];
            if (consumedInner.Contains(outer.OrigIdx))
            {
                continue;
            }

            CadClosedPolygonRecord? matchedInner = null;
            for (int j = i + 1; j < orderedCandidates.Count; j++)
            {
                var cand = orderedCandidates[j];
                if (consumedInner.Contains(cand.OrigIdx))
                {
                    continue;
                }

                double dx = cand.Poly.Centroid[0] - outer.Poly.Centroid[0];
                double dy = cand.Poly.Centroid[1] - outer.Poly.Centroid[1];
                if (dx * dx + dy * dy <= 0.05 * 0.05)
                {
                    consumedInner.Add(cand.OrigIdx);
                    if (cand.Area < outer.Area * 0.96)
                    {
                        matchedInner ??= cand.Poly;
                    }
                }
            }

            var poly = outer.Poly;
            var rule = outer.Rule;
            double zTop = rule?.ElevationM ?? defaultElevation;
            double colHeight = rule?.ColumnHeightM ?? defaultStoryHeight;
            if (colHeight <= 1.0e-3)
            {
                warnings.Add($"Skipped column polygon on layer '{poly.Layer}' due to non-positive column height {colHeight}.");
                continue;
            }

            double cx = poly.Centroid[0];
            double cy = poly.Centroid[1];
            double topZ = poly.Centroid[2] == 0.0 ? zTop : poly.Centroid[2];
            double botZ = topZ - colHeight;

            var userText = CadLayerResolver.BuildBaseUserText(rule, out _);
            userText["str.role"] = "column";

            if (!userText.ContainsKey("str.section"))
            {
                bool matchedFromText = false;
                if (options.MatchNearestSectionText
                    && CadAnnotationParser.TryFindNearestSectionMatch(
                        poly.Centroid,
                        poly.Centroid,
                        sectionTexts,
                        options.TextSearchRadiusM,
                        out var matchedColSec,
                        preferredWidthM: poly.WidthM > 0.05 ? poly.WidthM : null,
                        preferredDepthM: poly.DepthM > 0.05 ? poly.DepthM : null,
                        targetRole: "column")
                    && (poly.WidthM <= 0.05
                        || poly.DepthM <= 0.05
                        || string.Equals(matchedColSec.CodeRoleHint, "column", StringComparison.OrdinalIgnoreCase)))
                {
                    userText["str.section"] = matchedColSec.SectionId;
                    if (!string.IsNullOrWhiteSpace(matchedColSec.MaterialId) && !userText.ContainsKey("str.material"))
                    {
                        userText["str.material"] = matchedColSec.MaterialId!;
                    }
                    matchedTextSections++;
                    matchedFromText = true;
                }

                if (!matchedFromText)
                {
                    if (matchedInner != null && poly.WidthM > 0.05 && poly.DepthM > 0.05)
                    {
                        int bMm = Math.Max(50, (int)Math.Round(poly.WidthM * 1000.0 / 5.0) * 5);
                        int hMm = Math.Max(50, (int)Math.Round(poly.DepthM * 1000.0 / 5.0) * 5);
                        double wallM = 0.5 * (0.5 * (poly.WidthM - matchedInner.WidthM) + 0.5 * (poly.DepthM - matchedInner.DepthM));
                        int tMm = Math.Max(4, (int)Math.Round(wallM * 1000.0));
                        userText["str.section"] = $"BOX{bMm}x{hMm}x{tMm}";
                    }
                    else if (poly.WidthM > 0.05 && poly.DepthM > 0.05)
                    {
                        int bMm = Math.Max(50, (int)Math.Round(poly.WidthM * 1000.0 / 10.0) * 10);
                        int hMm = Math.Max(50, (int)Math.Round(poly.DepthM * 1000.0 / 10.0) * 10);
                        userText["str.section"] = $"{bMm}x{hMm}";
                    }
                }
            }

            rawLines.Add(new RawLineElement(
                new[] { cx, cy, botZ },
                new[] { cx, cy, topZ },
                userText,
                poly.Layer));
            extrudedColumnCentroids.Add((cx, cy));
            columnPolygonsExtruded++;
        }

        // 2. Partition line entities: hinge ticks, column outlines, double-line beams, and single-line beams/braces
        var columnOutlineLines = new List<(CadLineRecord Line, CadLayerRule? Rule)>();
        var doubleLineEdges = new List<(CadLineRecord Line, CadLayerRule? Rule)>();
        var singleBeamLines = new List<(CadLineRecord Line, CadLayerRule? Rule)>();
        var hingeMarkers = new List<(double X, double Y)>();

        foreach (CadLineRecord line in inspect.Lines)
        {
            CadLayerRule? rule = CadLayerResolver.ResolveLayerRule(line.Layer, options.Mapping);
            if (rule?.IsHingeMarker == true)
            {
                hingeMarkers.Add((
                    0.5 * (line.Start[0] + line.End[0]),
                    0.5 * (line.Start[1] + line.End[1])));
                continue;
            }
            if (rule?.IsLeader == true)
            {
                continue;
            }
            if (CadLayerResolver.ShouldSkipLayer(line.Layer, rule, options.Mapping))
            {
                continue;
            }
            if (IsColumnRoleActive(line.Layer, rule))
            {
                columnOutlineLines.Add((line, rule));
                continue;
            }
            if (rule?.DoubleLineBeams == true)
            {
                doubleLineEdges.Add((line, rule));
                continue;
            }
            singleBeamLines.Add((line, rule));
        }

        if (columnOutlineLines.Count > 0)
        {
            columnPolygonsExtruded += CadGeometryExtractor.ExtractColumnsFromLooseOutlineLines(
                columnOutlineLines,
                extrudedColumnCentroids,
                defaultElevation,
                defaultStoryHeight,
                rawLines);
        }

        var hingeGrid = CadAnnotationParser.BuildSpatialPointBucket(hingeMarkers, cellSize: 0.35);
        var beamRawLines = new List<RawLineElement>();

        // 2a. Extract paired double-line concrete beams
        if (doubleLineEdges.Count > 0)
        {
            var doubleLineRaw = new List<RawLineElement>();
            var centerlines = CadGeometryExtractor.ExtractDoubleLineBeamCenterlines(doubleLineEdges, defaultElevation);
            foreach (var cl in centerlines)
            {
                double len2d = Math.Sqrt(
                    (cl.End[0] - cl.Start[0]) * (cl.End[0] - cl.Start[0])
                    + (cl.End[1] - cl.Start[1]) * (cl.End[1] - cl.Start[1]));
                if (len2d < 0.35)
                {
                    continue; // Filter out short wall/opening end-cap artifacts
                }

                var userText = CadLayerResolver.BuildBaseUserText(cl.Rule, out string inferredRole);
                if (string.IsNullOrWhiteSpace(inferredRole))
                {
                    userText["str.role"] = "beam";
                }
                userText["__cad_width_m"] = cl.WidthM.ToString(CultureInfo.InvariantCulture);
                CadAnnotationParser.ApplyHingeMarkersIfNearby(cl.Start, cl.End, hingeGrid, userText);
                doubleLineRaw.Add(new RawLineElement(cl.Start, cl.End, userText, cl.Layer));
            }
            if (extendBeamTol > 0.0)
            {
                doubleLineRaw = CadTopologyRepair.BridgeCollinearBeamGaps(doubleLineRaw, extrudedColumnCentroids, Math.Min(0.55, extendBeamTol), maxAnchoredGapM: 1.55);
            }

            // Match section text AFTER collinear gap bridging using point-to-segment distance,
            // then inherit/fallback so short unlabelled spans never downgrade 400x1000 -> 400x800.
            CadAnnotationParser.AssignDoubleLineBeamSections(
                doubleLineRaw,
                sectionTexts,
                options.MatchNearestSectionText,
                options.TextSearchRadiusM,
                ref matchedTextSections);

            foreach (var el in doubleLineRaw)
            {
                el.UserText.Remove("__cad_width_m");
            }
            beamRawLines.AddRange(doubleLineRaw);
        }

        // 2b. Single-line beams/braces
        foreach (var (line, rule) in singleBeamLines)
        {
            double zOffset = rule?.ElevationM ?? defaultElevation;
            double[] p0 = CadLayerResolver.OffsetZIfFlat(line.Start, zOffset);
            double[] p1 = CadLayerResolver.OffsetZIfFlat(line.End, zOffset);

            var userText = CadLayerResolver.BuildBaseUserText(rule, out string inferredRole);
            if (string.IsNullOrWhiteSpace(inferredRole))
            {
                inferredRole = CadLayerResolver.InferRoleFromLayerName(line.Layer, defaultRole: string.Empty);
                if (!string.IsNullOrEmpty(inferredRole))
                {
                    userText["str.role"] = inferredRole;
                }
            }

            if (options.MatchNearestSectionText && !userText.ContainsKey("str.section"))
            {
                if (CadAnnotationParser.TryFindNearestSectionMatch(p0, p1, sectionTexts, options.TextSearchRadiusM, out var matchedBeamSec, targetRole: "beam"))
                {
                    userText["str.section"] = matchedBeamSec.SectionId;
                    if (!string.IsNullOrWhiteSpace(matchedBeamSec.MaterialId) && !userText.ContainsKey("str.material"))
                    {
                        userText["str.material"] = matchedBeamSec.MaterialId!;
                    }
                    matchedTextSections++;
                }
            }

            CadAnnotationParser.ApplyHingeMarkersIfNearby(p0, p1, hingeGrid, userText);
            beamRawLines.Add(new RawLineElement(p0, p1, userText, line.Layer));
        }

        // 2c. Snap eccentric column-row beams onto column-center axes while recording local Insertion Point offsets
        if (alignBeamsToColAxes && extrudedColumnCentroids.Count > 0 && beamRawLines.Count > 0)
        {
            beamRawLines = CadTopologyRepair.AlignBeamsToColumnCenterAxes(beamRawLines, extrudedColumnCentroids);
        }

        // 2d. Extend setback beam ends onto column centers & perpendicular girders
        if (extendBeamTol > 0.0 && beamRawLines.Count > 0)
        {
            beamRawLines = CadTopologyRepair.ExtendSetbackBeams(beamRawLines, extrudedColumnCentroids, extendBeamTol);
        }

        rawLines.AddRange(beamRawLines);

        // 3. Points -> supports / restraints
        foreach (CadPointRecord pt in inspect.Points)
        {
            CadLayerRule? rule = CadLayerResolver.ResolveLayerRule(pt.Layer, options.Mapping);
            if (CadLayerResolver.ShouldSkipLayer(pt.Layer, rule, options.Mapping))
            {
                continue;
            }

            double zOffset = rule?.ElevationM ?? defaultElevation;
            var userText = CadLayerResolver.BuildBaseUserText(rule, out _);
            if (!userText.ContainsKey("str.restraint") && CadLayerResolver.InferRoleFromLayerName(pt.Layer, "") == "support")
            {
                userText["str.restraint"] = "PINNED";
            }

            rawPoints.Add(new RawPointElement(CadLayerResolver.OffsetZIfFlat(pt.Position, zOffset), userText, pt.Layer));
        }

        string projectName = !string.IsNullOrWhiteSpace(options.ProjectName)
            ? options.ProjectName!
            : (!string.IsNullOrWhiteSpace(options.Mapping?.ProjectName)
                ? options.Mapping!.ProjectName!
                : Path.GetFileNameWithoutExtension(inputPath));

        // Build validated USM model (reuses TopologyBuilder + SectionCatalog + UsmValidator)
        var buildResult = TopologyBuilder.Build(
            rawLines,
            rawAreas,
            rawPoints,
            new TopologyBuildOptions
            {
                ProjectName = projectName,
                Source = "cad",
                CreatedBy = "StructAI.Cad",
                UnitScaleToMeters = 1.0,
                NodeMergeToleranceM = options.NodeMergeToleranceM,
                SplitIntersections = splitIntersections,
                AutoGenerateGb50009Combos = true,
            });
        warnings.AddRange(buildResult.Diagnostics.Warnings);

        if (!string.IsNullOrWhiteSpace(outputUsmPath))
        {
            UsmSerializer.Save(buildResult.Model, outputUsmPath);
        }

        if (!string.IsNullOrWhiteSpace(output3dmPath))
        {
            CadRhinoWriter.WriteRhino3dm(output3dmPath, buildResult.Model, rawLines, rawAreas, rawPoints, inspect.Texts, defaultElevation);
        }

        return new CadConvertReport
        {
            Ok = true,
            SourceFile = inspect.SourceFile,
            Output3dm = string.IsNullOrWhiteSpace(output3dmPath) ? null : Path.GetFullPath(output3dmPath),
            OutputUsm = string.IsNullOrWhiteSpace(outputUsmPath) ? null : Path.GetFullPath(outputUsmPath),
            AppliedScaleToMeters = inspect.AppliedScaleToMeters,
            NodeCount = buildResult.Model.Nodes.Count,
            MemberCount = buildResult.Model.Members.Count,
            AreaCount = buildResult.Model.Areas.Count,
            MatchedTextSections = matchedTextSections,
            ColumnPolygonsExtruded = columnPolygonsExtruded,
            Warnings = warnings.Distinct(StringComparer.Ordinal).Take(40).ToList(),
        };
    }
}
