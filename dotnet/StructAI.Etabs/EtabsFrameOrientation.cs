using ETABSv1;
using StructAI.Core;

namespace StructAI.Etabs;

/// <summary>
/// Reconciles ETABS frame I/J end orientation and local axes with USM member definitions.
/// ETABS <c>FrameObj.AddByCoord</c> may silently swap End I and End J based on member slope/axis
/// direction (see ETABS OAPI documentation for <c>AddByCoord</c>).
/// </summary>
public static class EtabsFrameOrientation
{
    public static double ResolveEtabsBetaDeg(
        UsmMember member,
        IReadOnlyList<double> pI,
        IReadOnlyList<double> pJ,
        bool isReversed)
    {
        if (!isReversed)
        {
            return member.Beta;
        }

        double dx = pJ[0] - pI[0];
        double dy = pJ[1] - pI[1];
        double dz = pJ[2] - pI[2];
        double len = Math.Sqrt(dx * dx + dy * dy + dz * dz);
        double horiz = len > 1.0e-12 ? Math.Sqrt(dx * dx + dy * dy) / len : 0.0;
        if (horiz < 1.0e-6)
        {
            // Vertical member flipped (-Z -> +Z): default e2 flips (-X -> +X) while e3 stays +Y,
            // so rotating by (180 - beta) keeps physical section orientation aligned.
            return Math.Abs(member.Beta) > 1.0e-9 ? 180.0 - member.Beta : 0.0;
        }

        // Non-vertical member flipped (e1_e = -e1_u): default e2 stays toward +Z while e3_e = -e3_u,
        // so negating beta keeps physical e2/e3 axes aligned in 3D space.
        return -member.Beta;
    }

    public static void NormalizeFrameForces(
        MemberForceResult mf,
        LocalAxes etabsAxes,
        LocalAxes usmAxes,
        bool isReversed)
    {
        int n = mf.Stations.Count;
        if (n == 0)
        {
            return;
        }

        double[] e1e = etabsAxes.E1;
        double[] e2e = etabsAxes.E2;
        double[] e3e = etabsAxes.E3;
        double[] e1u = usmAxes.E1;
        double[] e2u = usmAxes.E2;
        double[] e3u = usmAxes.E3;

        bool axesAligned =
            !isReversed
            && Dot(e1e, e1u) > 1.0 - 1.0e-9
            && Dot(e2e, e2u) > 1.0 - 1.0e-9
            && Dot(e3e, e3u) > 1.0 - 1.0e-9;
        if (axesAligned)
        {
            return;
        }

        double maxSta = isReversed ? mf.Stations.Max() : 0.0;
        double signDir = isReversed ? -1.0 : 1.0;

        var rows = new List<(double Sta, double P, double V2, double V3, double T, double M2, double M3)>(n);
        for (int k = 0; k < n; k++)
        {
            double sta = isReversed ? Math.Max(0.0, maxSta - mf.Stations[k]) : mf.Stations[k];
            double pk = mf.P[k];
            double v2k = mf.V2[k];
            double v3k = mf.V3[k];
            double tk = mf.T[k];
            double m2k = mf.M2[k];
            double m3k = mf.M3[k];

            double fx = pk * e1e[0] + v2k * e2e[0] + v3k * e3e[0];
            double fy = pk * e1e[1] + v2k * e2e[1] + v3k * e3e[1];
            double fz = pk * e1e[2] + v2k * e2e[2] + v3k * e3e[2];

            double mx = tk * e1e[0] - m2k * e2e[0] + m3k * e3e[0];
            double my = tk * e1e[1] - m2k * e2e[1] + m3k * e3e[1];
            double mz = tk * e1e[2] - m2k * e2e[2] + m3k * e3e[2];

            double pU = signDir * (fx * e1u[0] + fy * e1u[1] + fz * e1u[2]);
            double v2U = signDir * (fx * e2u[0] + fy * e2u[1] + fz * e2u[2]);
            double v3U = signDir * (fx * e3u[0] + fy * e3u[1] + fz * e3u[2]);

            double tU = signDir * (mx * e1u[0] + my * e1u[1] + mz * e1u[2]);
            double m2U = -signDir * (mx * e2u[0] + my * e2u[1] + mz * e2u[2]);
            double m3U = signDir * (mx * e3u[0] + my * e3u[1] + mz * e3u[2]);

            rows.Add((sta, pU, v2U, v3U, tU, m2U, m3U));
        }

        if (isReversed)
        {
            rows.Sort((a, b) => a.Sta.CompareTo(b.Sta));
        }

        mf.Stations.Clear();
        mf.P.Clear();
        mf.V2.Clear();
        mf.V3.Clear();
        mf.T.Clear();
        mf.M2.Clear();
        mf.M3.Clear();

        foreach (var row in rows)
        {
            mf.Stations.Add(row.Sta);
            mf.P.Add(row.P);
            mf.V2.Add(row.V2);
            mf.V3.Add(row.V3);
            mf.T.Add(row.T);
            mf.M2.Add(row.M2);
            mf.M3.Add(row.M3);
        }
    }

    internal static bool TryQueryEtabsFrameAxes(
        cSapModel sap,
        string etabsFrameName,
        out double[] pI,
        out double[] pJ,
        out LocalAxes axes)
    {
        pI = Array.Empty<double>();
        pJ = Array.Empty<double>();
        axes = new LocalAxes();

        string pt1 = string.Empty;
        string pt2 = string.Empty;
        if (sap.FrameObj.GetPoints(etabsFrameName, ref pt1, ref pt2) != 0)
        {
            return false;
        }

        double x1 = 0, y1 = 0, z1 = 0;
        double x2 = 0, y2 = 0, z2 = 0;
        if (sap.PointObj.GetCoordCartesian(pt1, ref x1, ref y1, ref z1, "Global") != 0
            || sap.PointObj.GetCoordCartesian(pt2, ref x2, ref y2, ref z2, "Global") != 0)
        {
            return false;
        }

        pI = new[] { x1, y1, z1 };
        pJ = new[] { x2, y2, z2 };

        double angDeg = 0.0;
        bool advanced = false;
        if (sap.FrameObj.GetLocalAxes(etabsFrameName, ref angDeg, ref advanced) != 0)
        {
            angDeg = 0.0;
        }

        axes = LocalAxesCalculator.ComputeCsiAxes(pI, pJ, angDeg);
        return true;
    }

    private static double Dot(double[] a, double[] b)
        => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}
