using System.Diagnostics;
using System.Text;

namespace StructAI.Etabs;

/// <summary>
/// Cross-process exclusive file lock serializing ETABS COM automation sessions.
/// </summary>
public sealed class ComProcessLock : IDisposable
{
    public const string DefaultLockPath = @"C:\Temp\structai_run\etabs_com.lock";

    private static readonly TimeSpan DefaultTimeout = TimeSpan.FromSeconds(120);
    private static readonly TimeSpan DefaultPollInterval = TimeSpan.FromMilliseconds(100);

    private readonly FileStream _stream;
    private int _disposed;

    private ComProcessLock(FileStream stream, string lockPath)
    {
        _stream = stream;
        LockPath = lockPath;
    }

    public string LockPath { get; }

    /// <summary>
    /// Acquire an exclusive file lock at <paramref name="lockPath"/> (defaults to <see cref="DefaultLockPath"/>).
    /// </summary>
    public static ComProcessLock Acquire(
        string? lockPath = null,
        TimeSpan? timeout = null,
        TimeSpan? pollInterval = null)
    {
        string resolvedPath = Path.GetFullPath(string.IsNullOrWhiteSpace(lockPath) ? DefaultLockPath : lockPath);
        string? parentDir = Path.GetDirectoryName(resolvedPath);
        if (!string.IsNullOrEmpty(parentDir))
        {
            Directory.CreateDirectory(parentDir);
        }

        TimeSpan effectiveTimeout = timeout ?? DefaultTimeout;
        if (effectiveTimeout < TimeSpan.Zero)
        {
            effectiveTimeout = TimeSpan.Zero;
        }

        TimeSpan effectivePoll = pollInterval ?? DefaultPollInterval;
        if (effectivePoll <= TimeSpan.Zero)
        {
            effectivePoll = TimeSpan.FromMilliseconds(10);
        }

        var stopwatch = Stopwatch.StartNew();
        while (true)
        {
            try
            {
                var stream = new FileStream(
                    resolvedPath,
                    FileMode.OpenOrCreate,
                    FileAccess.ReadWrite,
                    FileShare.None);
                try
                {
                    stream.SetLength(0);
                    string payload = $"pid={Environment.ProcessId};utc={DateTime.UtcNow:O}\n";
                    byte[] bytes = Encoding.UTF8.GetBytes(payload);
                    stream.Write(bytes, 0, bytes.Length);
                    stream.Flush();
                    return new ComProcessLock(stream, resolvedPath);
                }
                catch
                {
                    stream.Dispose();
                    throw;
                }
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                TimeSpan elapsed = stopwatch.Elapsed;
                if (elapsed >= effectiveTimeout)
                {
                    throw new TimeoutException(
                        $"Timed out after {effectiveTimeout.TotalSeconds:F2}s waiting for ETABS COM lock '{resolvedPath}'.",
                        ex);
                }

                TimeSpan remaining = effectiveTimeout - elapsed;
                TimeSpan sleepDuration = remaining < effectivePoll ? remaining : effectivePoll;
                if (sleepDuration > TimeSpan.Zero)
                {
                    Thread.Sleep(sleepDuration);
                }
            }
        }
    }

    public void Dispose()
    {
        if (Interlocked.Exchange(ref _disposed, 1) != 0)
        {
            return;
        }

        try
        {
            _stream.Dispose();
        }
        finally
        {
            TryDeleteLockFile(LockPath);
        }
    }

    private static void TryDeleteLockFile(string path)
    {
        try
        {
            if (File.Exists(path))
            {
                File.Delete(path);
            }
        }
        catch
        {
            // Ignore deletion failures if another waiter immediately grabbed the lock file.
        }
    }
}
