module.exports = {
  apps: [
    {
      name: "openmpra-packaging",
      cwd: __dirname,
      script: "./agentic-indexer/pm2_packaging_guard.py",
      interpreter: "python3",
      instances: 1,
      exec_mode: "fork",
      // The guard decides whether the saved PM2 entry should survive. This
      // must stay false so an ordinary runner exit is never immediately
      // restarted by PM2.
      autorestart: false,
      watch: false,
      kill_timeout: 60000,
      env: {
        PYTHONUNBUFFERED: "1",
        // Preserve failed records/transcripts for an explicit later
        // --retry-failed run; a reboot only resumes interrupted work.
        OPENMPRA_RETRY_FAILED: "0",
        OPENMPRA_PM2_APP: "openmpra-packaging",
      },
      out_file: "./agentic-workspace/pm2.stdout.log",
      error_file: "./agentic-workspace/pm2.stderr.log",
      merge_logs: true,
      time: true,
    },
  ],
};
