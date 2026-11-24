using StructAI.Core;
using Xunit;

namespace StructAI.Tests;

public class AxesTests
{
    [Fact]
    public void VerticalColumnUpHasExpectedCsiAxes()
    {
        var ax = LocalAxesCalculator.ComputeCsiAxes(new[] { 0.0, 0.0, 0.0 }, new[] { 0.0, 0.0, 3.6 });
        AssertVecEqual(new[] { 0.0, 0.0, 1.0 }, ax.E1);
        AssertVecEqual(new[] { 1.0, 0.0, 0.0 }, ax.E2);
        AssertVecEqual(new[] { 0.0, 1.0, 0.0 }, ax.E3);
        AssertRightHandedOrthonormal(ax);
    }

    [Fact]
    public void VerticalColumnDownHasExpectedCsiAxes()
    {
        var ax = LocalAxesCalculator.ComputeCsiAxes(new[] { 0.0, 0.0, 3.6 }, new[] { 0.0, 0.0, 0.0 });
        AssertVecEqual(new[] { 0.0, 0.0, -1.0 }, ax.E1);
        AssertVecEqual(new[] { -1.0, 0.0, 0.0 }, ax.E2);
        AssertVecEqual(new[] { 0.0, 1.0, 0.0 }, ax.E3);
        AssertRightHandedOrthonormal(ax);
    }

    [Fact]
    public void HorizontalXBeamHasUpwardLocal2Axis()
    {
        var ax = LocalAxesCalculator.ComputeCsiAxes(new[] { 0.0, 0.0, 3.6 }, new[] { 6.0, 0.0, 3.6 });
        AssertVecEqual(new[] { 1.0, 0.0, 0.0 }, ax.E1);
        AssertVecEqual(new[] { 0.0, 0.0, 1.0 }, ax.E2);
        AssertVecEqual(new[] { 0.0, -1.0, 0.0 }, ax.E3);
        AssertRightHandedOrthonormal(ax);
    }

    [Fact]
    public void HorizontalYBeamHasUpwardLocal2Axis()
    {
        var ax = LocalAxesCalculator.ComputeCsiAxes(new[] { 0.0, 0.0, 3.6 }, new[] { 0.0, 6.0, 3.6 });
        AssertVecEqual(new[] { 0.0, 1.0, 0.0 }, ax.E1);
        AssertVecEqual(new[] { 0.0, 0.0, 1.0 }, ax.E2);
        AssertVecEqual(new[] { 1.0, 0.0, 0.0 }, ax.E3);
        AssertRightHandedOrthonormal(ax);
    }

    [Fact]
    public void DiagonalBraceWithBetaRollPreservesOrthonormality()
    {
        var ax = LocalAxesCalculator.ComputeCsiAxes(new[] { 0.0, 0.0, 0.0 }, new[] { 4.0, 3.0, 5.0 }, 45.0);
        AssertRightHandedOrthonormal(ax);
        var ax90 = LocalAxesCalculator.ComputeCsiAxes(new[] { 0.0, 0.0, 3.6 }, new[] { 6.0, 0.0, 3.6 }, 90.0);
        AssertVecEqual(new[] { 0.0, -1.0, 0.0 }, ax90.E2);
        AssertVecEqual(new[] { 0.0, 0.0, -1.0 }, ax90.E3);
        AssertRightHandedOrthonormal(ax90);
    }

    [Fact]
    public void ZeroLengthOrInvalidCoordsThrow()
    {
        Assert.Throws<ArgumentException>(() =>
            LocalAxesCalculator.ComputeCsiAxes(new[] { 1.0, 2.0, 3.0 }, new[] { 1.0, 2.0, 3.0 }));
        Assert.Throws<ArgumentException>(() =>
            LocalAxesCalculator.ComputeCsiAxes(new[] { 1.0, 2.0 }, new[] { 1.0, 2.0, 3.0 }));
    }

    private static void AssertVecEqual(double[] expected, double[] actual)
    {
        for (int i = 0; i < 3; i++)
        {
            Assert.Equal(expected[i], actual[i], precision: 12);
        }
    }

    private static void AssertRightHandedOrthonormal(LocalAxes ax)
    {
        double Dot(double[] a, double[] b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
        Assert.Equal(1.0, Dot(ax.E1, ax.E1), precision: 12);
        Assert.Equal(1.0, Dot(ax.E2, ax.E2), precision: 12);
        Assert.Equal(1.0, Dot(ax.E3, ax.E3), precision: 12);
        Assert.Equal(0.0, Dot(ax.E1, ax.E2), precision: 12);
        Assert.Equal(0.0, Dot(ax.E2, ax.E3), precision: 12);
        Assert.Equal(0.0, Dot(ax.E3, ax.E1), precision: 12);

        double cx = ax.E1[1] * ax.E2[2] - ax.E1[2] * ax.E2[1];
        double cy = ax.E1[2] * ax.E2[0] - ax.E1[0] * ax.E2[2];
        double cz = ax.E1[0] * ax.E2[1] - ax.E1[1] * ax.E2[0];
        Assert.Equal(ax.E3[0], cx, precision: 12);
        Assert.Equal(ax.E3[1], cy, precision: 12);
        Assert.Equal(ax.E3[2], cz, precision: 12);
    }
}
