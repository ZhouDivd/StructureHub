using System.Globalization;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using StructAI.Core;

namespace StructAI.Yjk;

/// <summary>
/// Exports a validated USM v0.1 model directly into a YJK (盈建科) compatible SQLite `.ydb` database.
/// </summary>
public static class YjkExporter
{
    internal const double ToMm = 1000.0;

    private static readonly JsonSerializerOptions MappingJsonOptions = new()
    {
        WriteIndented = true,
        Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
    };

    private sealed record ExportedMemberTarget(
        int SegId,
        int StoryId,
        int ElementKind,
        double LengthM);

    public static YdbExportReport Export(
        UsmModel model,
        string outputYdbPath,
        YdbExportOptions? options = null,
        string? inputUsmPath = null)
    {
        options ??= new YdbExportOptions();
        string fullOut = Path.GetFullPath(outputYdbPath);
        string? parent = Path.GetDirectoryName(fullOut);
        if (!string.IsNullOrEmpty(parent))
        {
            Directory.CreateDirectory(parent);
        }
        if (File.Exists(fullOut))
        {
            File.Delete(fullOut);
        }

        var nodeMap = model.Nodes.ToDictionary(n => n.Id, StringComparer.Ordinal);
        var sectionMap = model.Sections.ToDictionary(s => s.Id, StringComparer.Ordinal);
        var materialMap = model.Materials.ToDictionary(m => m.Id, StringComparer.OrdinalIgnoreCase);
        bool hasStoryConcept = UsmStructureClassifier.HasStoryConcept(model);

        var report = new YdbExportReport
        {
            Ok = true,
            InputUsm = inputUsmPath,
            OutputYdb = fullOut,
        };

        var stories = YjkStoryBuilder.BuildStories(model, nodeMap, options);
        report.StoryCount = stories.Count;

        var csb = new SqliteConnectionStringBuilder { DataSource = fullOut, Pooling = false };
        using var conn = new SqliteConnection(csb.ToString());
        conn.Open();
        using var tx = conn.BeginTransaction();

        foreach (string ddl in YdbSchema.SchemaDdl)
        {
            using var cmd = conn.CreateCommand();
            cmd.Transaction = tx;
            cmd.CommandText = ddl;
            cmd.ExecuteNonQuery();
        }

        int nextGlobalId = 1;
        int NextId() => nextGlobalId++;

        stories = stories
            .Select(s => s with { Id = NextId(), FloorId = NextId() })
            .ToList();

        var mapping = new YjkExportMapping
        {
            Project = model.Meta.Project ?? string.Empty,
            HasStoryConcept = hasStoryConcept,
        };

        foreach (var s in stories)
        {
            Exec(conn, tx,
                "INSERT INTO tblStdFlr (ID, No_, Height) VALUES (@id, @no, @h)",
                ("@id", s.Id), ("@no", s.No), ("@h", s.HeightMm));
            Exec(conn, tx,
                "INSERT INTO tblFloor (ID, No_, Name, StdFlrID, LevelB, Height) VALUES (@id, @no, @nm, @sf, @lb, @h)",
                ("@id", s.FloorId), ("@no", s.No), ("@nm", s.Name), ("@sf", s.Id), ("@lb", s.LevelBMm), ("@h", (double)s.HeightMm));

            foreach (var (kind, val) in YdbSchema.DefaultStdFlrParas)
            {
                Exec(conn, tx,
                    "INSERT INTO tblStdFlrPara (StdFlrID, Kind, ParaVal) VALUES (@sf, @kd, @val)",
                    ("@sf", s.Id), ("@kd", kind), ("@val", val));
            }

            mapping.Stories.Add(new YjkStoryMapEntry
            {
                StoryNo = s.No,
                StdFlrId = s.Id,
                FloorId = s.FloorId,
                Name = s.Name,
                BotM = Math.Round(s.BotM, 6),
                TopM = Math.Round(s.TopM, 6),
            });
        }

        // Per-story joint and grid deduplication registries
        int nextJointNo = 1;
        var perStoryJointNo = new Dictionary<int, int>();
        var jointCache = new Dictionary<(int StoryId, long XKey, long YKey, long ZKey), (int Id, int No, int StoryNoSeq, int HDiffMm)>();

        (int Id, int No, int StoryNoSeq) GetOrCreateJoint(int storyId, double xM, double yM, double zM, int hDiffMm)
        {
            long xKey = (long)Math.Round(xM * ToMm);
            long yKey = (long)Math.Round(yM * ToMm);
            long zKey = hasStoryConcept ? 0L : (long)Math.Round(zM * ToMm);
            var key = (storyId, xKey, yKey, zKey);
            if (jointCache.TryGetValue(key, out var existing))
            {
                return (existing.Id, existing.No, existing.StoryNoSeq);
            }

            int id = NextId();
            int no = nextJointNo++;
            int storySeq = perStoryJointNo.TryGetValue(storyId, out int curSeq) ? curSeq + 1 : 1;
            perStoryJointNo[storyId] = storySeq;
            double xMm = Math.Round(xM * ToMm, 3);
            double yMm = Math.Round(yM * ToMm, 3);
            Exec(conn, tx,
                "INSERT INTO tblJoint (ID, No_, StdFlrID, X, Y, HDiff) VALUES (@id, @no, @sf, @x, @y, @hd)",
                ("@id", id), ("@no", no), ("@sf", storyId), ("@x", xMm), ("@y", yMm), ("@hd", hDiffMm));
            jointCache[key] = (id, no, storySeq, hDiffMm);
            report.JointCount++;
            return (id, no, storySeq);
        }

        void RecordNodeMapping(UsmNode node, YjkStory story, int jtId, int jtNo, int storySeq)
        {
            if (mapping.Nodes.ContainsKey(node.Id)) return;
            mapping.Nodes[node.Id] = new YjkNodeMapEntry
            {
                UsmId = node.Id,
                YdbId = jtId,
                YdbNo = jtNo,
                StoryNo = story.No,
                StoryJointNo = storySeq,
                Xyz = new[] { node.Xyz[0], node.Xyz[1], node.Xyz[2] },
            };
        }

        int nextAxisNo = 1;
        int nextGridNo = 1;
        var gridCache = new Dictionary<(int StoryId, int JtMin, int JtMax), int>();

        int GetOrCreateGrid(int storyId, int jt1Id, int jt2Id)
        {
            int jMin = Math.Min(jt1Id, jt2Id);
            int jMax = Math.Max(jt1Id, jt2Id);
            var key = (storyId, jMin, jMax);
            if (gridCache.TryGetValue(key, out int existingGrid))
            {
                return existingGrid;
            }

            int axisId = NextId();
            int axisNo = nextAxisNo++;
            Exec(conn, tx,
                "INSERT INTO tblAxis (ID, No_, StdFlrID, Jt1ID, Jt2ID, Name) VALUES (@id, @no, @sf, @j1, @j2, @nm)",
                ("@id", axisId), ("@no", axisNo), ("@sf", storyId), ("@j1", jt1Id), ("@j2", jt2Id), ("@nm", axisNo.ToString(CultureInfo.InvariantCulture)));

            int gridId = NextId();
            int gridNo = nextGridNo++;
            Exec(conn, tx,
                "INSERT INTO tblGrid (ID, No_, StdFlrID, Jt1ID, Jt2ID, AxisID) VALUES (@id, @no, @sf, @j1, @j2, @ax)",
                ("@id", gridId), ("@no", gridNo), ("@sf", storyId), ("@j1", jt1Id), ("@j2", jt2Id), ("@ax", axisId));
            gridCache[key] = gridId;
            return gridId;
        }

        // Section tables by element role
        var colSectCache = new Dictionary<string, int>(StringComparer.Ordinal);
        var beamSectCache = new Dictionary<string, int>(StringComparer.Ordinal);
        var braceSectCache = new Dictionary<string, int>(StringComparer.Ordinal);
        var wallSectCache = new Dictionary<string, int>(StringComparer.Ordinal);
        int nextColSectNo = 1, nextBeamSectNo = 1, nextBraceSectNo = 1, nextWallSectNo = 1;

        int EnsureSectionRow(string table, Dictionary<string, int> cache, ref int nextNo, UsmSection? sec, string fallbackId)
        {
            string key = sec?.Id ?? fallbackId;
            if (cache.TryGetValue(key, out int existing))
            {
                return existing;
            }

            int id = NextId();
            int no = nextNo++;
            int yjkSectCode = 1000 + no;
            int mat = YjkSectionMapper.ResolveYjkMaterialCode(sec, materialMap);
            var (kind, shapeVal, bMm, hMm) = YjkSectionMapper.FormatYjkShape(sec, mat, yjkSectCode);
            string displayName = key.Length > 64 ? key[..64] : key;

            Exec(conn, tx,
                $"INSERT INTO {table} (ID, No_, Name, Mat, Kind, ShapeVal, ShapeVal1, b, h) VALUES (@id, @no, @nm, @mat, @kind, @sv, @sv1, @b, @h)",
                ("@id", id), ("@no", no), ("@nm", displayName), ("@mat", mat), ("@kind", kind), ("@sv", shapeVal), ("@sv1", string.Empty), ("@b", bMm), ("@h", hMm));
            cache[key] = id;
            report.SectionCount++;
            return id;
        }

        int EnsureWallSection(UsmSection? sec, string fallbackId)
        {
            string key = sec?.Id ?? fallbackId;
            if (wallSectCache.TryGetValue(key, out int existing))
            {
                return existing;
            }

            int id = NextId();
            int no = nextWallSectNo++;
            int mat = YjkSectionMapper.ResolveYjkMaterialCode(sec, materialMap);
            double tM = sec != null && sec.Dims.TryGetValue("thickness", out double t) ? t : 0.25;
            int bMm = Math.Max(50, (int)Math.Round(tM * ToMm));
            Exec(conn, tx,
                "INSERT INTO tblWallSect (ID, No_, Mat, Kind, B, H) VALUES (@id, @no, @mat, 1, @b, 0)",
                ("@id", id), ("@no", no), ("@mat", mat), ("@b", bMm));
            wallSectCache[key] = id;
            report.SectionCount++;
            return id;
        }

        // Precompute slab surface DEAD / LIVE loads (kN/m^2)
        var patternTypes = BuildPatternTypeMap(model.LoadPatterns);
        var (areaDeadLoads, areaLiveLoads) = AggregateAreaLoads(model.Loads?.Area, patternTypes, options.WriteLoads, report.Warnings);

        // Member emission
        int nextColNo = 1, nextBeamNo = 1, nextBraceNo = 1, nextWallNo = 1, nextSlabNo = 1;
        var perStoryColSeq = new Dictionary<int, int>();
        var perStoryBeamSeq = new Dictionary<int, int>();
        var perStoryBraceSeq = new Dictionary<int, int>();
        var exportedMembers = new Dictionary<string, ExportedMemberTarget>(StringComparer.Ordinal);

        static int NextSeq(Dictionary<int, int> dict, int storyId)
        {
            int next = dict.TryGetValue(storyId, out int cur) ? cur + 1 : 1;
            dict[storyId] = next;
            return next;
        }

        foreach (UsmMember m in model.Members)
        {
            if (!nodeMap.TryGetValue(m.INode, out var ni) || !nodeMap.TryGetValue(m.JNode, out var nj))
            {
                report.Warnings.Add($"Skipped member '{m.Id}': missing endpoint node.");
                continue;
            }

            sectionMap.TryGetValue(m.SectionId, out var sec);
            UsmMaterial? mat = sec != null && materialMap.TryGetValue(sec.MaterialId, out var foundMat) ? foundMat : null;
            string role = (m.Role ?? "beam").Trim().ToLowerInvariant();

            double dx = nj.Xyz[0] - ni.Xyz[0];
            double dy = nj.Xyz[1] - ni.Xyz[1];
            double dz = nj.Xyz[2] - ni.Xyz[2];
            double dxy = Math.Sqrt(dx * dx + dy * dy);
            double lengthM = Math.Sqrt(dx * dx + dy * dy + dz * dz);

            if (role == "column" && dxy <= 0.05)
            {
                var (bot, top) = ni.Xyz[2] <= nj.Xyz[2] ? (ni, nj) : (nj, ni);
                var story = YjkStoryBuilder.MatchStoryByTopZ(stories, top.Xyz[2]);
                int sectId = EnsureSectionRow("tblColSect", colSectCache, ref nextColSectNo, sec, m.SectionId);
                int topHDiff = (int)Math.Round((top.Xyz[2] - story.TopM) * ToMm);
                var (jtId, jtNo, jtSeq) = GetOrCreateJoint(story.Id, top.Xyz[0], top.Xyz[1], top.Xyz[2], topHDiff);
                RecordNodeMapping(top, story, jtId, jtNo, jtSeq);

                int hDiffB = (int)Math.Round((bot.Xyz[2] - story.BotM) * ToMm);
                int eccX = (int)Math.Round((m.OffsetLocal?.ElementAtOrDefault(2) ?? 0.0) * ToMm);
                int eccY = (int)Math.Round((m.OffsetLocal?.ElementAtOrDefault(1) ?? 0.0) * ToMm);

                int colId = NextId();
                int colNo = nextColNo++;
                int colSeq = NextSeq(perStoryColSeq, story.Id);
                Exec(conn, tx,
                    "INSERT INTO tblColSeg (ID, No_, StdFlrID, SectID, JtID, EccX, EccY, Rotation, HDiffB, ColcapId, Cut_Col, Cut_Cap, Cut_Slab) VALUES (@id, @no, @sf, @sec, @jt, @ex, @ey, @rot, @hdb, -1, '', '', '')",
                    ("@id", colId), ("@no", colNo), ("@sf", story.Id), ("@sec", sectId), ("@jt", jtId),
                    ("@ex", eccX), ("@ey", eccY), ("@rot", m.Beta), ("@hdb", hDiffB));
                report.ColumnCount++;
                exportedMembers[m.Id] = new ExportedMemberTarget(colId, story.Id, ElementKind: 1, lengthM);
                mapping.Members[m.Id] = BuildMemberMap(m, "column", colId, colNo, story.No, colSeq, ni, nj, lengthM);

                if (options.WriteMaterialProperties)
                {
                    YjkSectionMapper.WriteMaterialGradeProperty(conn, tx, colId, gjKind: 11, mat);
                }
            }
            else if (role is "brace" or "truss" || (role != "column" && Math.Abs(dz) > 0.25) || dxy < 1e-4)
            {
                if (dxy < 1e-4 && Math.Abs(dz) < 1e-4)
                {
                    continue;
                }

                double topZ = Math.Max(ni.Xyz[2], nj.Xyz[2]);
                var story = YjkStoryBuilder.MatchStoryByTopZ(stories, topZ);
                int sectId = EnsureSectionRow("tblBraceSect", braceSectCache, ref nextBraceSectNo, sec, m.SectionId);
                int hDiff1 = (int)Math.Round((ni.Xyz[2] - story.TopM) * ToMm);
                int hDiff2 = (int)Math.Round((nj.Xyz[2] - story.TopM) * ToMm);
                var (jt1, jt1No, jt1Seq) = GetOrCreateJoint(story.Id, ni.Xyz[0], ni.Xyz[1], ni.Xyz[2], hasStoryConcept ? 0 : hDiff1);
                var (jt2, jt2No, jt2Seq) = GetOrCreateJoint(story.Id, nj.Xyz[0], nj.Xyz[1], nj.Xyz[2], hasStoryConcept ? 0 : hDiff2);
                RecordNodeMapping(ni, story, jt1, jt1No, jt1Seq);
                RecordNodeMapping(nj, story, jt2, jt2No, jt2Seq);
                if (jt1 == jt2)
                {
                    report.Warnings.Add($"Skipped degenerate vertical brace '{m.Id}' at joint {jt1}.");
                    continue;
                }

                int braceId = NextId();
                int braceNo = nextBraceNo++;
                int braceSeq = NextSeq(perStoryBraceSeq, story.Id);
                Exec(conn, tx,
                    "INSERT INTO tblBraceSeg (ID, No_, StdFlrID, SectID, Jt1ID, Jt2ID, EccX1, EccY1, HDiff1, EccX2, EccY2, HDiff2, Rotation) VALUES (@id, @no, @sf, @sec, @j1, @j2, 0, 0, @h1, 0, 0, @h2, @rot)",
                    ("@id", braceId), ("@no", braceNo), ("@sf", story.Id), ("@sec", sectId), ("@j1", jt1), ("@j2", jt2),
                    ("@h1", hDiff1), ("@h2", hDiff2), ("@rot", m.Beta));
                report.BraceCount++;
                exportedMembers[m.Id] = new ExportedMemberTarget(braceId, story.Id, ElementKind: 3, lengthM);
                mapping.Members[m.Id] = BuildMemberMap(m, "brace", braceId, braceNo, story.No, braceSeq, ni, nj, lengthM);

                if (options.WriteMaterialProperties)
                {
                    YjkSectionMapper.WriteMaterialGradeProperty(conn, tx, braceId, gjKind: 13, mat);
                }
            }
            else
            {
                double avgZ = 0.5 * (ni.Xyz[2] + nj.Xyz[2]);
                var story = YjkStoryBuilder.MatchStoryByTopZ(stories, avgZ);
                int sectId = EnsureSectionRow("tblBeamSect", beamSectCache, ref nextBeamSectNo, sec, m.SectionId);
                double zOffMm = (m.OffsetLocal?.ElementAtOrDefault(1) ?? 0.0) * ToMm;
                int hDiff1 = (int)Math.Round((ni.Xyz[2] - story.TopM) * ToMm + zOffMm);
                int hDiff2 = (int)Math.Round((nj.Xyz[2] - story.TopM) * ToMm + zOffMm);
                var (jt1, jt1No, jt1Seq) = GetOrCreateJoint(story.Id, ni.Xyz[0], ni.Xyz[1], ni.Xyz[2], hasStoryConcept ? 0 : hDiff1);
                var (jt2, jt2No, jt2Seq) = GetOrCreateJoint(story.Id, nj.Xyz[0], nj.Xyz[1], nj.Xyz[2], hasStoryConcept ? 0 : hDiff2);
                RecordNodeMapping(ni, story, jt1, jt1No, jt1Seq);
                RecordNodeMapping(nj, story, jt2, jt2No, jt2Seq);
                if (jt1 == jt2)
                {
                    report.Warnings.Add($"Skipped zero-plan-length beam '{m.Id}'.");
                    continue;
                }

                int gridId = GetOrCreateGrid(story.Id, jt1, jt2);
                int eccMm = (int)Math.Round((m.OffsetLocal?.ElementAtOrDefault(2) ?? 0.0) * ToMm);

                int beamId = NextId();
                int beamNo = nextBeamNo++;
                int beamSeq = NextSeq(perStoryBeamSeq, story.Id);
                Exec(conn, tx,
                    "INSERT INTO tblBeamSeg (ID, No_, StdFlrID, SectID, GridID, Ecc, HDiff1, HDiff2, Rotation) VALUES (@id, @no, @sf, @sec, @gr, @ecc, @h1, @h2, @rot)",
                    ("@id", beamId), ("@no", beamNo), ("@sf", story.Id), ("@sec", sectId), ("@gr", gridId),
                    ("@ecc", eccMm), ("@h1", hDiff1), ("@h2", hDiff2), ("@rot", m.Beta));
                report.BeamCount++;
                exportedMembers[m.Id] = new ExportedMemberTarget(beamId, story.Id, ElementKind: 5, lengthM);
                mapping.Members[m.Id] = BuildMemberMap(m, "beam", beamId, beamNo, story.No, beamSeq, ni, nj, lengthM);

                bool relI = YjkSectionMapper.HasBendingRelease(m.ReleasesI);
                bool relJ = YjkSectionMapper.HasBendingRelease(m.ReleasesJ);
                if (relI || relJ)
                {
                    string relVal = string.Format(
                        CultureInfo.InvariantCulture,
                        "0,{0},{1},-1,0,0,-1,1.000,-1,-1,-1,-1,0",
                        relI ? 1 : 0,
                        relJ ? 1 : 0);
                    Exec(conn, tx,
                        "INSERT INTO tblProperty (ID, Name, Type, ShapeVal) VALUES (@id, 'SpBeam', 12, @val)",
                        ("@id", beamId), ("@val", relVal));
                    report.ReleaseCount++;
                }

                if (options.WriteMaterialProperties)
                {
                    YjkSectionMapper.WriteMaterialGradeProperty(conn, tx, beamId, gjKind: 12, mat);
                }
            }
        }

        // Areas -> Walls and Slabs
        foreach (UsmArea area in model.Areas)
        {
            var pts = area.NodeIds
                .Where(nid => nodeMap.ContainsKey(nid))
                .Select(nid => nodeMap[nid].Xyz)
                .ToList();
            if (pts.Count < 3) continue;

            UsmSection? sec = !string.IsNullOrWhiteSpace(area.SectionId) && sectionMap.TryGetValue(area.SectionId, out var foundSec)
                ? foundSec
                : null;
            string matId = !string.IsNullOrWhiteSpace(area.MaterialId)
                ? area.MaterialId
                : (sec?.MaterialId ?? string.Empty);
            UsmMaterial? mat = !string.IsNullOrWhiteSpace(matId) && materialMap.TryGetValue(matId, out var foundMat)
                ? foundMat
                : null;
            string role = (area.Type ?? "slab").Trim().ToLowerInvariant();

            if (role == "wall")
            {
                double minZ = pts.Min(p => p[2]);
                double maxZ = pts.Max(p => p[2]);
                var botPts = pts.Where(p => Math.Abs(p[2] - minZ) <= 0.15).ToList();
                if (botPts.Count < 2) continue;

                double[] pA = botPts[0], pB = botPts[^1];
                double bestD2 = -1;
                for (int i = 0; i < botPts.Count; i++)
                {
                    for (int j = i + 1; j < botPts.Count; j++)
                    {
                        double d2 = Math.Pow(botPts[j][0] - botPts[i][0], 2) + Math.Pow(botPts[j][1] - botPts[i][1], 2);
                        if (d2 > bestD2)
                        {
                            bestD2 = d2;
                            pA = botPts[i];
                            pB = botPts[j];
                        }
                    }
                }
                if (bestD2 < 1e-4) continue;

                var story = YjkStoryBuilder.MatchStoryByTopZ(stories, maxZ);
                int sectId = EnsureWallSection(sec, area.SectionId ?? area.Id);
                var (jt1, _, _) = GetOrCreateJoint(story.Id, pA[0], pA[1], pA[2], 0);
                var (jt2, _, _) = GetOrCreateJoint(story.Id, pB[0], pB[1], pB[2], 0);
                int gridId = GetOrCreateGrid(story.Id, jt1, jt2);
                int hDiff1 = (int)Math.Round((maxZ - story.TopM) * ToMm);
                int hDiffB = (int)Math.Round((minZ - story.BotM) * ToMm);

                int wallId = NextId();
                int wallNo = nextWallNo++;
                Exec(conn, tx,
                    "INSERT INTO tblWallSeg (ID, No_, StdFlrID, SectID, GridID, Ecc, HDiff1, HDiff2, HDiffB, sloping, EccDown, offset1, offset2) VALUES (@id, @no, @sf, @sec, @gr, 0, @h1, @h2, @hb, 0, 0, 0, 0)",
                    ("@id", wallId), ("@no", wallNo), ("@sf", story.Id), ("@sec", sectId), ("@gr", gridId),
                    ("@h1", hDiff1), ("@h2", hDiff1), ("@hb", hDiffB));
                report.WallCount++;
                mapping.Areas[area.Id] = new YjkAreaMapEntry { UsmId = area.Id, Kind = "wall", YdbId = wallId, YdbNo = wallNo, StoryNo = story.No };

                if (options.WriteMaterialProperties)
                {
                    YjkSectionMapper.WriteMaterialGradeProperty(conn, tx, wallId, gjKind: 1, mat);
                }
            }
            else
            {
                double avgZ = pts.Average(p => p[2]);
                var story = YjkStoryBuilder.MatchStoryByTopZ(stories, avgZ);
                double thickM = area.Thickness > 0.0
                    ? area.Thickness
                    : (sec != null && sec.Dims.TryGetValue("thickness", out double th) ? th : 0.12);
                int thickMm = Math.Max(40, (int)Math.Round(thickM * ToMm));
                string vx = string.Join(",", pts.Select(p => Math.Round(p[0] * ToMm, 2).ToString(CultureInfo.InvariantCulture)));
                string vy = string.Join(",", pts.Select(p => Math.Round(p[1] * ToMm, 2).ToString(CultureInfo.InvariantCulture)));
                string vz = string.Join(",", pts.Select(p => Math.Round((p[2] - story.TopM) * ToMm, 2).ToString(CultureInfo.InvariantCulture)));
                double xc = Math.Round(pts.Average(p => p[0]) * ToMm, 2);
                double yc = Math.Round(pts.Average(p => p[1]) * ToMm, 2);
                double deadVal = Math.Round(areaDeadLoads.GetValueOrDefault(area.Id, 0.0), 3);
                double liveVal = Math.Round(areaLiveLoads.GetValueOrDefault(area.Id, 0.0), 3);
                if (deadVal != 0.0 || liveVal != 0.0)
                {
                    report.LoadCount++;
                }

                int slabId = NextId();
                int slabNo = nextSlabNo++;
                Exec(conn, tx,
                    "INSERT INTO tblSlab (ID, No_, StdFlrID, GridsID, VertexX, VertexY, VertexZ, RoomIsHole, Thickness, cc, dead, live, TransWay, Ang1, Ang2, nEdge, EdgeSupport, Shape, xc, yc) VALUES (@id, @no, @sf, '', @vx, @vy, @vz, 0, @th, 0, @dead, @live, 0, 0, 0, @ne, '', 1, @xc, @yc)",
                    ("@id", slabId), ("@no", slabNo), ("@sf", story.Id),
                    ("@vx", vx), ("@vy", vy), ("@vz", vz), ("@th", thickMm),
                    ("@dead", deadVal), ("@live", liveVal),
                    ("@ne", pts.Count), ("@xc", xc), ("@yc", yc));
                report.SlabCount++;
                mapping.Areas[area.Id] = new YjkAreaMapEntry { UsmId = area.Id, Kind = "slab", YdbId = slabId, YdbNo = slabNo, StoryNo = story.No };
            }
        }

        // Line & Point loads -> tblLoadSect + tblLoadSeg
        if (options.WriteLoads && model.Loads != null)
        {
            EmitMemberAndNodeLoads(
                conn,
                tx,
                NextId,
                model,
                nodeMap,
                stories,
                mapping,
                exportedMembers,
                patternTypes,
                hasStoryConcept,
                GetOrCreateJoint,
                RecordNodeMapping,
                report);
        }

        // Concrete unit weight (kN/m^3) for tblProjectPara ID 801
        double concUnitWeight = ResolveConcreteUnitWeight(model.Materials);
        report.ConcreteUnitWeightKnM3 = concUnitWeight;

        int currentGlobalId = nextGlobalId - 1;
        double baseConnectElevM = ResolveBaseConnectMaxElevM(model, nodeMap, stories);
        InsertProjectPara(conn, tx, 1, "20130301");
        InsertProjectPara(conn, tx, 4, currentGlobalId.ToString(CultureInfo.InvariantCulture));
        InsertProjectPara(conn, tx, 5, "1");
        InsertProjectPara(conn, tx, 109, Math.Round(baseConnectElevM, 4).ToString("0.####", CultureInfo.InvariantCulture));
        InsertProjectPara(conn, tx, 604, "60402");
        InsertProjectPara(conn, tx, 801, concUnitWeight.ToString("0.##", CultureInfo.InvariantCulture));

        tx.Commit();

        string mapPath = !string.IsNullOrWhiteSpace(options.MappingOutputPath)
            ? Path.GetFullPath(options.MappingOutputPath)
            : fullOut + ".mapping.json";
        string? mapParent = Path.GetDirectoryName(mapPath);
        if (!string.IsNullOrEmpty(mapParent))
        {
            Directory.CreateDirectory(mapParent);
        }
        File.WriteAllText(
            mapPath,
            JsonSerializer.Serialize(mapping, MappingJsonOptions),
            new UTF8Encoding(encoderShouldEmitUTF8Identifier: false));
        report.MappingPath = mapPath;

        return report;
    }

    private static double ResolveConcreteUnitWeight(List<UsmMaterial> materials)
    {
        foreach (var mat in materials)
        {
            if (string.Equals(mat.Type, "concrete", StringComparison.OrdinalIgnoreCase) && mat.Density > 0.0)
            {
                return Math.Round(mat.Density, 2);
            }
        }
        return 25.0;
    }

    private static Dictionary<string, string> BuildPatternTypeMap(List<UsmLoadPattern> patterns)
    {
        var map = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        foreach (var lp in patterns)
        {
            if (!string.IsNullOrWhiteSpace(lp.Id))
            {
                map[lp.Id.Trim()] = (lp.Type ?? "other").Trim().ToLowerInvariant();
            }
        }
        return map;
    }

    private static int? ResolveYjkLoadCondition(string patternId, Dictionary<string, string> patternTypes, List<string> warnings)
    {
        string key = (patternId ?? string.Empty).Trim();
        string ptype = patternTypes.TryGetValue(key, out string? found) ? found : string.Empty;
        if (string.IsNullOrEmpty(ptype))
        {
            string upper = key.ToUpperInvariant();
            if (upper.Contains("DEAD") || upper == "DL" || upper == "D") ptype = "dead";
            else if (upper.Contains("LIVE") || upper == "LL" || upper == "L") ptype = "live";
            else if (upper.Contains("WIND") || upper.StartsWith("WX") || upper.StartsWith("WY")) ptype = "wind";
            else if (upper.Contains("SEIS") || upper.StartsWith("EX") || upper.StartsWith("EY")) ptype = "seismic";
            else ptype = "dead";
        }

        if (ptype == "dead") return 0;
        if (ptype == "live") return 1;
        if (ptype is "wind" or "seismic")
        {
            warnings.Add($"Skipped '{patternId}' ({ptype}) explicit load row: YJK generates wind/seismic actions automatically from mass and parameters.");
            return null;
        }
        return 0;
    }

    private static (Dictionary<string, double> Dead, Dictionary<string, double> Live) AggregateAreaLoads(
        List<AreaLoad>? areaLoads,
        Dictionary<string, string> patternTypes,
        bool writeLoads,
        List<string> warnings)
    {
        var dead = new Dictionary<string, double>(StringComparer.Ordinal);
        var live = new Dictionary<string, double>(StringComparer.Ordinal);
        if (!writeLoads || areaLoads == null) return (dead, live);

        foreach (var al in areaLoads)
        {
            int? cond = ResolveYjkLoadCondition(al.Pattern, patternTypes, warnings);
            if (cond == null) continue;
            string dir = (al.Direction ?? "gravity").Trim().ToLowerInvariant();
            double mag = dir is "z" or "global_z" ? -al.Value : al.Value;
            var target = cond == 1 ? live : dead;
            target[al.AreaId] = target.GetValueOrDefault(al.AreaId, 0.0) + mag;
        }
        return (dead, live);
    }

    private delegate (int Id, int No, int StoryNoSeq) JointResolver(int storyId, double xM, double yM, double zM, int hDiffMm);
    private delegate void NodeMapper(UsmNode node, YjkStory story, int jtId, int jtNo, int storySeq);

    private static void EmitMemberAndNodeLoads(
        SqliteConnection conn,
        SqliteTransaction tx,
        Func<int> nextId,
        UsmModel model,
        Dictionary<string, UsmNode> nodeMap,
        List<YjkStory> stories,
        YjkExportMapping mapping,
        Dictionary<string, ExportedMemberTarget> exportedMembers,
        Dictionary<string, string> patternTypes,
        bool hasStoryConcept,
        JointResolver getOrCreateJoint,
        NodeMapper recordNodeMapping,
        YdbExportReport report)
    {
        var loadSectCache = new Dictionary<(int Kind, string ShapeVal), int>();
        int nextLoadSectNo = 1;
        int nextLoadSegNo = 1;

        int EnsureLoadSect(int elementKind, string shapeVal)
        {
            var key = (elementKind, shapeVal);
            if (loadSectCache.TryGetValue(key, out int existing))
            {
                return existing;
            }
            int id = nextId();
            int no = nextLoadSectNo++;
            Exec(conn, tx,
                "INSERT INTO tblLoadSect (ID, No, ElementKind, ShapeVal, strName) VALUES (@id, @no, @ek, @sv, '')",
                ("@id", id), ("@no", no), ("@ek", elementKind), ("@sv", shapeVal));
            loadSectCache[key] = id;
            return id;
        }

        void InsertLoadSeg(int sectId, int loadType, int elemId, int storyId)
        {
            int id = nextId();
            int no = nextLoadSegNo++;
            Exec(conn, tx,
                "INSERT INTO tblLoadSeg (ID, No, SectID, Type, ElementID, strParas1, nPtCnt, strParasX, strParasY, strParasZ, StdFlrID) VALUES (@id, @no, @sid, @tp, @eid, '0.00,0.00,0.00,0.00,0.00,', 0, '', '', '', @sf)",
                ("@id", id), ("@no", no), ("@sid", sectId), ("@tp", loadType), ("@eid", elemId), ("@sf", storyId));
            report.LoadCount++;
        }

        foreach (var ll in model.Loads.Line)
        {
            if (!exportedMembers.TryGetValue(ll.MemberId, out var target))
            {
                report.Warnings.Add($"Skipped line load on unknown member '{ll.MemberId}'.");
                continue;
            }
            int? cond = ResolveYjkLoadCondition(ll.Pattern, patternTypes, report.Warnings);
            if (cond == null) continue;

            string dir = (ll.Direction ?? "gravity").Trim().ToLowerInvariant();
            double vi = dir is "z" or "global_z" ? -ll.ValI : ll.ValI;
            double vj = dir is "z" or "global_z" ? -ll.ValJ : ll.ValJ;

            string shapeVal;
            if (dir is "x" or "y" or "local_2" or "local_3")
            {
                double vAvg = 0.5 * (vi + vj);
                shapeVal = string.Format(CultureInfo.InvariantCulture, "21.000,{0:0.000},0.000,0.000,0.000,0.000,0.000,", vAvg);
            }
            else if (Math.Abs(vi - vj) <= 1e-6 && ll.DistI <= 1e-4 && ll.DistJ >= 1.0 - 1e-4)
            {
                shapeVal = string.Format(CultureInfo.InvariantCulture, "1.000,{0:0.000},0.000,0.000,0.000,0.000,0.000,", vi);
            }
            else
            {
                double aM = Math.Max(0.0, ll.DistI * target.LengthM);
                double spanM = Math.Max(0.01, (ll.DistJ - ll.DistI) * target.LengthM);
                shapeVal = string.Format(
                    CultureInfo.InvariantCulture,
                    "11.000,{0:0.000},{1:0.000},{2:0.000},{3:0.000},0.000,0.000,",
                    vi, vj, aM, spanM);
            }

            int sectId = EnsureLoadSect(target.ElementKind, shapeVal);
            InsertLoadSeg(sectId, cond.Value, target.SegId, target.StoryId);
        }

        var storyByNo = stories.ToDictionary(s => s.No);
        foreach (var pl in model.Loads.Point)
        {
            if (!nodeMap.TryGetValue(pl.NodeId, out var node))
            {
                report.Warnings.Add($"Skipped point load on unknown node '{pl.NodeId}'.");
                continue;
            }
            int? cond = ResolveYjkLoadCondition(pl.Pattern, patternTypes, report.Warnings);
            if (cond == null) continue;

            int jtId, storyId;
            if (mapping.Nodes.TryGetValue(pl.NodeId, out var nodeEntry))
            {
                jtId = nodeEntry.YdbId;
                storyId = storyByNo[nodeEntry.StoryNo].Id;
            }
            else
            {
                var story = YjkStoryBuilder.MatchStoryByTopZ(stories, node.Xyz[2]);
                int hDiff = hasStoryConcept ? 0 : (int)Math.Round((node.Xyz[2] - story.TopM) * ToMm);
                var (createdId, createdNo, createdSeq) = getOrCreateJoint(story.Id, node.Xyz[0], node.Xyz[1], node.Xyz[2], hDiff);
                recordNodeMapping(node, story, createdId, createdNo, createdSeq);
                jtId = createdId;
                storyId = story.Id;
            }

            // WriteLoadYDB.CreateShapeVal slot layout: [Fz, Mx, My, Fx, Fy, 0, 0]
            double fx = pl.Forces.ElementAtOrDefault(0);
            double fy = pl.Forces.ElementAtOrDefault(1);
            double fz = pl.Forces.ElementAtOrDefault(2);
            double mx = pl.Forces.ElementAtOrDefault(3);
            double my = pl.Forces.ElementAtOrDefault(4);
            string shapeVal = string.Format(
                CultureInfo.InvariantCulture,
                "{0:0.000},{1:0.000},{2:0.000},{3:0.000},{4:0.000},0.000,0.000,",
                fz, mx, my, fx, fy);

            int sectId = EnsureLoadSect(0, shapeVal);
            InsertLoadSeg(sectId, cond.Value, jtId, storyId);
        }
    }

    private static YjkMemberMapEntry BuildMemberMap(
        UsmMember m,
        string kind,
        int ydbId,
        int ydbNo,
        int storyNo,
        int storyElemNo,
        UsmNode ni,
        UsmNode nj,
        double lengthM)
    {
        return new YjkMemberMapEntry
        {
            UsmId = m.Id,
            Kind = kind,
            YdbId = ydbId,
            YdbNo = ydbNo,
            StoryNo = storyNo,
            StoryElemNo = storyElemNo,
            INode = m.INode,
            JNode = m.JNode,
            StartXyz = new[] { ni.Xyz[0], ni.Xyz[1], ni.Xyz[2] },
            EndXyz = new[] { nj.Xyz[0], nj.Xyz[1], nj.Xyz[2] },
            LengthM = Math.Round(lengthM, 6),
        };
    }

    private static double ResolveBaseConnectMaxElevM(
        UsmModel model,
        Dictionary<string, UsmNode> nodeMap,
        List<YjkStory> stories)
    {
        if (stories.Count == 0)
        {
            return 0.0;
        }

        double defaultBaseM = stories[0].BotM;
        var verticalTopNodeIds = new HashSet<string>(StringComparer.Ordinal);
        var verticalBotNodeIds = new HashSet<string>(StringComparer.Ordinal);

        foreach (var m in model.Members)
        {
            if (!nodeMap.TryGetValue(m.INode, out var ni) || !nodeMap.TryGetValue(m.JNode, out var nj))
            {
                continue;
            }
            string role = (m.Role ?? string.Empty).Trim().ToLowerInvariant();
            double zi = ni.Xyz[2];
            double zj = nj.Xyz[2];
            if (role == "column" || Math.Abs(zi - zj) > 0.25)
            {
                bool iIsBot = zi <= zj;
                verticalBotNodeIds.Add(iIsBot ? m.INode : m.JNode);
                verticalTopNodeIds.Add(iIsBot ? m.JNode : m.INode);
            }
        }

        foreach (var area in model.Areas)
        {
            if (!string.Equals(area.Type, "wall", StringComparison.OrdinalIgnoreCase))
            {
                continue;
            }
            var pts = area.NodeIds.Where(nodeMap.ContainsKey).ToList();
            if (pts.Count == 0)
            {
                continue;
            }
            double minZ = pts.Min(id => nodeMap[id].Xyz[2]);
            double maxZ = pts.Max(id => nodeMap[id].Xyz[2]);
            if (maxZ - minZ <= 0.1)
            {
                continue;
            }
            foreach (string id in pts)
            {
                double z = nodeMap[id].Xyz[2];
                if (Math.Abs(z - minZ) <= 0.05)
                {
                    verticalBotNodeIds.Add(id);
                }
                else if (Math.Abs(z - maxZ) <= 0.05)
                {
                    verticalTopNodeIds.Add(id);
                }
            }
        }

        double? maxRestrainedBaseZ = null;
        foreach (string nid in verticalBotNodeIds)
        {
            if (verticalTopNodeIds.Contains(nid))
            {
                continue;
            }
            if (!nodeMap.TryGetValue(nid, out var node))
            {
                continue;
            }
            if (node.Restraint != null && node.Restraint.Length >= 3 && node.Restraint[2])
            {
                double z = node.Xyz[2];
                maxRestrainedBaseZ = maxRestrainedBaseZ.HasValue
                    ? Math.Max(maxRestrainedBaseZ.Value, z)
                    : z;
            }
        }

        return maxRestrainedBaseZ.HasValue
            ? Math.Max(defaultBaseM, maxRestrainedBaseZ.Value)
            : defaultBaseM;
    }

    private static void InsertProjectPara(SqliteConnection conn, SqliteTransaction tx, int id, string val)
        => Exec(conn, tx, "INSERT INTO tblProjectPara (ID, ParaVal) VALUES (@id, @val)", ("@id", id), ("@val", val));

    internal static void Exec(SqliteConnection conn, SqliteTransaction tx, string sql, params (string Name, object? Value)[] parameters)
    {
        using var cmd = conn.CreateCommand();
        cmd.Transaction = tx;
        cmd.CommandText = sql;
        foreach (var (name, val) in parameters)
        {
            cmd.Parameters.AddWithValue(name, val ?? DBNull.Value);
        }
        cmd.ExecuteNonQuery();
    }
}
