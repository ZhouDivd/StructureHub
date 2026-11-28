using Microsoft.Data.Sqlite;
using StructAI.Core;

namespace StructAI.Yjk;

internal static class YjkSectionMapper
{
    internal static int ResolveYjkMaterialCode(UsmSection? sec, Dictionary<string, UsmMaterial> materialMap)
    {
        if (sec != null)
        {
            if (materialMap.TryGetValue(sec.MaterialId, out var mat))
            {
                return string.Equals(mat.Type, "steel", StringComparison.OrdinalIgnoreCase) ? 5 : 6;
            }
            if (sec.Shape is "i_section" or "box" or "pipe")
            {
                return 5;
            }
        }
        return 6;
    }

    internal static (int Kind, string ShapeVal, int BMm, int HMm) FormatYjkShape(
        UsmSection? sec,
        int mat,
        int yjkSectCode)
    {
        if (sec == null)
        {
            return (1, $"1,400,600,{mat},{yjkSectCode},", 400, 600);
        }

        static int Mm(double valM, int fallback) => valM > 1e-5 ? Math.Max(1, (int)Math.Round(valM * YjkExporter.ToMm)) : fallback;

        switch (sec.Shape)
        {
            case "i_section":
            {
                int h = Mm(sec.Dims.GetValueOrDefault("h"), 400);
                int bf = Mm(sec.Dims.GetValueOrDefault("bf", sec.Dims.GetValueOrDefault("b")), 200);
                int tw = Mm(sec.Dims.GetValueOrDefault("tw"), 8);
                int tf = Mm(sec.Dims.GetValueOrDefault("tf"), 12);
                return (2, $"2,{tw},{h},{bf},{tf},{bf},{tf},{mat},{yjkSectCode},", bf, h);
            }
            case "box":
            {
                int h = Mm(sec.Dims.GetValueOrDefault("h"), 400);
                int b = Mm(sec.Dims.GetValueOrDefault("b"), 400);
                int tw = Mm(sec.Dims.GetValueOrDefault("tw"), 16);
                int tf = Mm(sec.Dims.GetValueOrDefault("tf", sec.Dims.GetValueOrDefault("tw")), 16);
                return (7, $"7,{b},{h},{tf},{tw},{tf},{tw},{mat},{yjkSectCode},", b, h);
            }
            case "circle":
            {
                int d = Mm(sec.Dims.GetValueOrDefault("d", sec.Dims.GetValueOrDefault("od")), 500);
                return (3, $"3,{d},{mat},{yjkSectCode},", d, d);
            }
            case "pipe":
            {
                int od = Mm(sec.Dims.GetValueOrDefault("od"), 300);
                int tw = Mm(sec.Dims.GetValueOrDefault("tw"), 10);
                int idMm = Math.Max(2, od - 2 * tw);
                return (8, $"8,{od},{idMm},{mat},{yjkSectCode},", od, idMm);
            }
            case "tapered":
            {
                double hi = sec.Dims.GetValueOrDefault("h_i", sec.Dims.GetValueOrDefault("h", 0.5));
                double hj = sec.Dims.GetValueOrDefault("h_j", hi);
                int hAvg = Mm(0.5 * (hi + hj), 500);
                double bfVal = sec.Dims.GetValueOrDefault("bf", sec.Dims.GetValueOrDefault("b", 0.25));
                int bMm = Mm(bfVal, 250);
                if (sec.Dims.ContainsKey("tw") || sec.Dims.ContainsKey("tf"))
                {
                    int tw = Mm(sec.Dims.GetValueOrDefault("tw"), 10);
                    int tf = Mm(sec.Dims.GetValueOrDefault("tf"), 14);
                    return (2, $"2,{tw},{hAvg},{bMm},{tf},{bMm},{tf},{mat},{yjkSectCode},", bMm, hAvg);
                }
                return (1, $"1,{bMm},{hAvg},{mat},{yjkSectCode},", bMm, hAvg);
            }
            default: // "rect" or fallback
            {
                int b = Mm(sec.Dims.GetValueOrDefault("b"), 400);
                int h = Mm(sec.Dims.GetValueOrDefault("h"), 600);
                return (1, $"1,{b},{h},{mat},{yjkSectCode},", b, h);
            }
        }
    }

    internal static bool HasBendingRelease(bool[]? rel)
        => rel != null && rel.Length >= 6 && (rel[4] || rel[5]);

    internal static void WriteMaterialGradeProperty(SqliteConnection conn, SqliteTransaction tx, int segId, int gjKind, UsmMaterial? mat)
    {
        if (mat == null || string.IsNullOrWhiteSpace(mat.Grade)) return;
        string grade = mat.Grade.Trim().ToUpperInvariant();

        if (string.Equals(mat.Type, "steel", StringComparison.OrdinalIgnoreCase))
        {
            if (grade.StartsWith('S') && grade.Length >= 4 && char.IsDigit(grade[1]))
            {
                grade = "Q" + grade[1..];
            }
            YjkExporter.Exec(conn, tx,
                "INSERT INTO tblProperty (ID, Name, Type, ShapeVal) VALUES (@id, 'gangh', @tp, @val)",
                ("@id", segId), ("@tp", gjKind), ("@val", "#" + grade));
        }
        else if (grade != "C30")
        {
            YjkExporter.Exec(conn, tx,
                "INSERT INTO tblProperty (ID, Name, Type, ShapeVal) VALUES (@id, 'hntdj', @tp, @val)",
                ("@id", segId), ("@tp", gjKind), ("@val", "#" + grade));
        }
    }
}
