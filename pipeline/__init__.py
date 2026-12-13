"""Studio Autopilot cloud pipeline.

The hourly Claude scheduled task runs ``python -m pipeline.run``. The pipeline is a stateless runner: it
reads the job state from this repository, does the next pending steps, commits and pushes. LLM work
(research, writing, reviewing contact sheets, Gmail, posting) is done by the Claude session itself through
``--next-llm-task`` / ``--validate``.
"""

__version__ = "1.0.0"
