using StructAI.Core;
using StructAI.Etabs;
using Xunit;

namespace StructAI.Tests;

public class EtabsOrientationTests
{
    [Fact]
    public void NormalizeFrameForcesReconcilesReversedInclinedMemberToUsmEquilibrium()
    {
        // Reproduces RING_007 / RIB_001 behavior when ETABS AddByCoord swaps PointI <-> PointJ.
        double[] pI = { 0.0, 0.0, 6.0 };
        double[] pJ = { 3.297639013045072, 0.0, 5.748559880597657 };
        LocalAxes usmAxes = LocalAxesCalculator.ComputeCsiAxes(pI, pJ, 0.0);
        LocalAxes etabsAxes = LocalAxesCalculator.ComputeCsiAxes(pJ, pI, 0.0);

        // ETABS output on the swapped I->J member under pure point load at N_001:
        // Station 0.0 is actually at pJ (N_002), and Station L is at pI (N_001).
        var mf = new MemberForceResult
        {
            Stations = new List<double> { 0.0, 1.65360402, 3.30720804 },
            P = new List<double> { -11.017656, -11.017656, -11.017656 },
            V2 = new List<double> { 0.049827, 0.049827, 0.049827 },
            V3 = new List<double> { 0.0, 0.0, 0.0 },
            T = new List<double> { 0.0, 0.0, 0.0 },
            M2 = new List<double> { 0.0, 0.0, 0.0 },
            M3 = new List<double> { 0.071071, -0.011322, -0.093715 },
        };

        EtabsFrameOrientation.NormalizeFrameForces(mf, etabsAxes, usmAxes, isReversed: true);

        Assert.Equal(0.0, mf.Stations[0], 6);
        Assert.Equal(3.30720804, mf.Stations[2], 6);
        Assert.Equal(-11.017656, mf.P[0], 6);
        Assert.Equal(-0.049827, mf.V2[0], 6);
        Assert.Equal(-0.093715, mf.M3[0], 6);
        Assert.Equal(0.071071, mf.M3[2], 6);
    }

    [Fact]
    public void NormalizeFrameForcesPreservesRolledNonVerticalReversedMemberAxes()
    {
        double[] pI = { 6.519, 0.0, 5.0 };
        double[] pJ = { 5.6456, 3.2595, 5.0 };
        var member = new UsmMember
        {
            Id = "M_ROLLED",
            INode = "N1",
            JNode = "N2",
            SectionId = "S1",
            Beta = 35.0,
        };

        double etabsBeta = EtabsFrameOrientation.ResolveEtabsBetaDeg(member, pI, pJ, isReversed: true);
        LocalAxes usmAxes = LocalAxesCalculator.ComputeCsiAxes(pI, pJ, member.Beta);
        LocalAxes etabsAxes = LocalAxesCalculator.ComputeCsiAxes(pJ, pI, etabsBeta);

        var mf = new MemberForceResult
        {
            Stations = new List<double> { 0.0, 3.3745 },
            P = new List<double> { -43.66, -43.66 },
            V2 = new List<double> { 0.7677, -0.2254 },
            V3 = new List<double> { -0.0191, -0.0191 },
            T = new List<double> { -0.0177, -0.0177 },
            M2 = new List<double> { 0.0322, -0.0322 },
            M3 = new List<double> { -0.7067, 0.2084 },
        };

        // Force acting ON N1 (USM i-end = ETABS j-end) before normalization using etabsAxes:
        double[] fEtabsOnN1 =
        {
            -(mf.P[1] * etabsAxes.E1[0] + mf.V2[1] * etabsAxes.E2[0] + mf.V3[1] * etabsAxes.E3[0]),
            -(mf.P[1] * etabsAxes.E1[1] + mf.V2[1] * etabsAxes.E2[1] + mf.V3[1] * etabsAxes.E3[1]),
            -(mf.P[1] * etabsAxes.E1[2] + mf.V2[1] * etabsAxes.E2[2] + mf.V3[1] * etabsAxes.E3[2]),
        };

        EtabsFrameOrientation.NormalizeFrameForces(mf, etabsAxes, usmAxes, isReversed: true);

        // Force acting ON N1 using normalized USM i-end forces & usmAxes must match identically:
        double[] fUsmOnN1 =
        {
            mf.P[0] * usmAxes.E1[0] + mf.V2[0] * usmAxes.E2[0] + mf.V3[0] * usmAxes.E3[0],
            mf.P[0] * usmAxes.E1[1] + mf.V2[0] * usmAxes.E2[1] + mf.V3[0] * usmAxes.E3[1],
            mf.P[0] * usmAxes.E1[2] + mf.V2[0] * usmAxes.E2[2] + mf.V3[0] * usmAxes.E3[2],
        };

        for (int i = 0; i < 3; i++)
        {
            Assert.Equal(fEtabsOnN1[i], fUsmOnN1[i], 6);
        }
    }
}
