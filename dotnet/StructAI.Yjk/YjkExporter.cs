using System.Globalization;
using Microsoft.Data.Sqlite;
using StructAI.Core;

namespace StructAI.Yjk;

/// <summary>
/// Exports a validated USM v0.1 model directly into a YJK (盈建科) compatible SQLite `.ydb` database.
/// </summary>
public static class YjkExporter
{
    internal const double ToMm = 1000.0;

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

        var report = new YdbExportReport
        {
            Ok = true,
            InputUsm = inputUsmPath,
            OutputYdb = fullOut,
        };

        var stories = YjkStoryBuilder.BuildStories(model, nodeMap, options);
        report.StoryCount = stories.Count;

        // Open SQLite connection (Pooling=false avoids lingering file locks on Windows after Dispose)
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

        // Single global ID sequence across all YDB entity tables (matches YJKExportDataContext.NewId())
        int nextGlobalId = 1;
        int NextId() => nextGlobalId++;

        var resolvedStories = stories
            .Select(s => s with { Id = NextId(), FloorId = NextId() })
            .ToList();
        stories = resolvedStories;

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
        }

        // Per-story joint and grid deduplication registries
        int nextJointNo = 1;
        var jointCache = new Dictionary<(int StoryId, long XKey, long YKey), (int Id, int HDiffMm)>();

        int GetOrCreateJoint(int storyId, double xM, double yM, int hDiffMm)
        {
            long xKey = (long)Math.Round(xM * ToMm);
            long yKey = (long)Math.Round(yM * ToMm);
            var key = (storyId, xKey, yKey);
            if (jointCache.TryGetValue(key, out var existing))
            {
                return existing.Id;
            }

            int id = NextId();
            int no = nextJointNo++;
            double xMm = Math.Round(xM * ToMm, 3);
            double yMm = Math.Round(yM * ToMm, 3);
            Exec(conn, tx,
                "INSERT INTO tblJoint (ID, No_, StdFlrID, X, Y, HDiff) VALUES (@id, @no, @sf, @x, @y, @hd)",
                ("@id", id), ("@no", no), ("@sf", storyId), ("@x", xMm), ("@y", yMm), ("@hd", hDiffMm));
            jointCache[key] = (id, hDiffMm);
            report.JointCount++;
            return id;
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

        // Member emission
        int nextColNo = 1, nextBeamNo = 1, nextBraceNo = 1, nextWallNo = 1, nextSlabNo = 1;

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

            double dz = Math.Abs(nj.Xyz[2] - ni.Xyz[2]);
            double dxy = Math.Sqrt(
                (nj.Xyz[0] - ni.Xyz[0]) * (nj.Xyz[0] - ni.Xyz[0])
                + (nj.Xyz[1] - ni.Xyz[1]) * (nj.Xyz[1] - ni.Xyz[1]));

            if (role == "column" && dxy <= 0.05)
            {
                var (bot, top) = ni.Xyz[2] <= nj.Xyz[2] ? (ni, nj) : (nj, ni);
                var story = YjkStoryBuilder.MatchStoryByTopZ(stories, top.Xyz[2]);
                int sectId = EnsureSectionRow("tblColSect", colSectCache, ref nextColSectNo, sec, m.SectionId);
                int jtId = GetOrCreateJoint(story.Id, top.Xyz[0], top.Xyz[1], (int)Math.Round((top.Xyz[2] - story.TopM) * ToMm));
                int hDiffB = (int)Math.Round((bot.Xyz[2] - story.BotM) * ToMm);
                int eccX = (int)Math.Round((m.OffsetLocal?.ElementAtOrDefault(2) ?? 0.0) * ToMm);
                int eccY = (int)Math.Round((m.OffsetLocal?.ElementAtOrDefault(1) ?? 0.0) * ToMm);

                int colId = NextId();
                int colNo = nextColNo++;
                Exec(conn, tx,
                    "INSERT INTO tblColSeg (ID, No_, StdFlrID, SectID, JtID, EccX, EccY, Rotation, HDiffB, ColcapId, Cut_Col, Cut_Cap, Cut_Slab) VALUES (@id, @no, @sf, @sec, @jt, @ex, @ey, @rot, @hdb, -1, '', '', '')",
                    ("@id", colId), ("@no", colNo), ("@sf", story.Id), ("@sec", sectId), ("@jt", jtId),
                    ("@ex", eccX), ("@ey", eccY), ("@rot", m.Beta), ("@hdb", hDiffB));
                report.ColumnCount++;

                if (options.WriteMaterialProperties)
                {
                    YjkSectionMapper.WriteMaterialGradeProperty(conn, tx, colId, gjKind: 11, mat);
                }
            }
            else if (role is "brace" or "truss" || (role != "column" && dz > 0.25) || dxy < 1e-4)
            {
                if (dxy < 1e-4 && dz < 1e-4)
                {
                    continue;
                }

                double topZ = Math.Max(ni.Xyz[2], nj.Xyz[2]);
                var story = YjkStoryBuilder.MatchStoryByTopZ(stories, topZ);
                int sectId = EnsureSectionRow("tblBraceSect", braceSectCache, ref nextBraceSectNo, sec, m.SectionId);
                int hDiff1 = (int)Math.Round((ni.Xyz[2] - story.TopM) * ToMm);
                int hDiff2 = (int)Math.Round((nj.Xyz[2] - story.TopM) * ToMm);
                int jt1 = GetOrCreateJoint(story.Id, ni.Xyz[0], ni.Xyz[1], 0);
                int jt2 = GetOrCreateJoint(story.Id, nj.Xyz[0], nj.Xyz[1], 0);
                if (jt1 == jt2)
                {
                    report.Warnings.Add($"Skipped degenerate vertical brace '{m.Id}' at joint {jt1}.");
                    continue;
                }

                int braceId = NextId();
                int braceNo = nextBraceNo++;
                Exec(conn, tx,
                    "INSERT INTO tblBraceSeg (ID, No_, StdFlrID, SectID, Jt1ID, Jt2ID, EccX1, EccY1, HDiff1, EccX2, EccY2, HDiff2, Rotation) VALUES (@id, @no, @sf, @sec, @j1, @j2, 0, 0, @h1, 0, 0, @h2, @rot)",
                    ("@id", braceId), ("@no", braceNo), ("@sf", story.Id), ("@sec", sectId), ("@j1", jt1), ("@j2", jt2),
                    ("@h1", hDiff1), ("@h2", hDiff2), ("@rot", m.Beta));
                report.BraceCount++;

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
                int jt1 = GetOrCreateJoint(story.Id, ni.Xyz[0], ni.Xyz[1], 0);
                int jt2 = GetOrCreateJoint(story.Id, nj.Xyz[0], nj.Xyz[1], 0);
                if (jt1 == jt2)
                {
                    report.Warnings.Add($"Skipped zero-plan-length beam '{m.Id}'.");
                    continue;
                }

                int gridId = GetOrCreateGrid(story.Id, jt1, jt2);
                double zOffMm = (m.OffsetLocal?.ElementAtOrDefault(1) ?? 0.0) * ToMm;
                int hDiff1 = (int)Math.Round((ni.Xyz[2] - story.TopM) * ToMm + zOffMm);
                int hDiff2 = (int)Math.Round((nj.Xyz[2] - story.TopM) * ToMm + zOffMm);
                int eccMm = (int)Math.Round((m.OffsetLocal?.ElementAtOrDefault(2) ?? 0.0) * ToMm);

                int beamId = NextId();
                int beamNo = nextBeamNo++;
                Exec(conn, tx,
                    "INSERT INTO tblBeamSeg (ID, No_, StdFlrID, SectID, GridID, Ecc, HDiff1, HDiff2, Rotation) VALUES (@id, @no, @sf, @sec, @gr, @ecc, @h1, @h2, @rot)",
                    ("@id", beamId), ("@no", beamNo), ("@sf", story.Id), ("@sec", sectId), ("@gr", gridId),
                    ("@ecc", eccMm), ("@h1", hDiff1), ("@h2", hDiff2), ("@rot", m.Beta));
                report.BeamCount++;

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

                // Pick two farthest baseline points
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
                int jt1 = GetOrCreateJoint(story.Id, pA[0], pA[1], 0);
                int jt2 = GetOrCreateJoint(story.Id, pB[0], pB[1], 0);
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

                int slabId = NextId();
                int slabNo = nextSlabNo++;
                Exec(conn, tx,
                    "INSERT INTO tblSlab (ID, No_, StdFlrID, GridsID, VertexX, VertexY, VertexZ, RoomIsHole, Thickness, cc, dead, live, TransWay, Ang1, Ang2, nEdge, EdgeSupport, Shape, xc, yc) VALUES (@id, @no, @sf, '', @vx, @vy, @vz, 0, @th, 0, 0, 0, 0, 0, 0, @ne, '', 1, @xc, @yc)",
                    ("@id", slabId), ("@no", slabNo), ("@sf", story.Id),
                    ("@vx", vx), ("@vy", vy), ("@vz", vz), ("@th", thickMm), ("@ne", pts.Count), ("@xc", xc), ("@yc", yc));
                report.SlabCount++;
            }
        }

        // Standard YJK project metadata parameters (verified from ExportToYdbByNodeService.SaveToDb)
        int currentGlobalId = nextGlobalId - 1;
        InsertProjectPara(conn, tx, 1, "20130301");
        InsertProjectPara(conn, tx, 4, currentGlobalId.ToString(CultureInfo.InvariantCulture));
        InsertProjectPara(conn, tx, 5, "1");
        InsertProjectPara(conn, tx, 109, stories[0].LevelBMm.ToString(CultureInfo.InvariantCulture));
        InsertProjectPara(conn, tx, 604, "60402");
        InsertProjectPara(conn, tx, 801, "803");

        tx.Commit();
        return report;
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
