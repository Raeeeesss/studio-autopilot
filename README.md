Studio Autopilot

AI-powered video production automation — from planning to publishing.

Studio Autopilot is a video production automation system built to streamline the creation of short-form videos using cloud orchestration, on-device AI media generation, automated quality checks, and human-approved publishing.

The project combines cloud-based processing with an iPad-powered generation workflow to reduce the need for expensive GPU infrastructure.

Overview

Studio Autopilot coordinates the major stages of video production:

* Content research and planning
* Script and storyboard generation
* AI image and video generation
* Voice generation and audio processing
* Video editing and assembly
* Automated quality assurance
* Human review and approval
* Publishing workflow coordination

The system is designed around an approval-first workflow, keeping the final publishing decision under human control.

Architecture

Studio Autopilot uses two primary components.

1. Cloud Orchestration

The cloud component coordinates production tasks and manages the overall workflow.

Responsibilities include:

* Planning video production jobs
* Generating scripts and shot lists
* Managing job states and task queues
* Processing generated media
* Generating voiceovers
* Assembling and checking final videos
* Preparing videos for review and publishing

2. iPad Media Worker

The iPad component performs media generation locally using Draw Things.

It uses Scriptable and iOS Shortcuts to:

* Retrieve queued generation tasks
* Generate image keyframes
* Produce animated video clips
* Report generation status
* Upload generated media to the cloud workflow

Communication Layer

GitHub acts as the communication and state-sharing layer between the cloud and iPad components.

Structured JSON files manage jobs, queues, shots, and execution status. Generated media is transferred through GitHub Releases.

Workflow

Content Research
       |
       v
Script and Storyboard
       |
       v
Shot Queue
       |
       v
iPad AI Generation
       |
       v
Media Upload
       |
       v
Voice and Video Assembly
       |
       v
Automated Quality Checks
       |
       v
Human Review
       |
       v
Approval and Publishing

Human Approval System

Studio Autopilot is designed to require human approval before publishing.

The review workflow supports three actions:

* APPROVE — Approve the generated video for publishing.
* REGEN — Request changes and regenerate the content.
* REJECT — Reject the current production job.

This approach combines automated production with human oversight.

Technology Stack

Technology	Purpose
Python	Cloud orchestration and media processing
JavaScript	iPad worker automation
FFmpeg	Video and audio processing
GitHub	Workflow communication and media transfer
Draw Things	On-device AI image and video generation
Scriptable	iPad task execution
iOS Shortcuts	Worker scheduling
AI language models	Research, planning and script generation
AI voice models	Narration generation

Repository Structure

studio-autopilot/
├── assets/       # Fonts, audio and visual assets
├── ipad/         # iPad worker and capability detection
├── jobs/         # Production jobs and state
├── pipeline/     # Python orchestration and processing
├── playbook/     # Brand guidelines and learnings
├── series/       # Story and character planning
├── voices/       # Voice configuration
├── scripts/      # Setup and utility scripts
└── tests/        # Python and JavaScript tests

Setup

General setup instructions:

* SETUP.md — Cloud and project setup.
* TAB_SETUP.md — iPad worker setup.

The iPad workflow requires Draw Things, Scriptable, and iOS Shortcuts.

Running the Pipeline

Run commands from the project directory.

# Start a production run
python -m pipeline.run --begin
# Run another processing pass
python -m pipeline.run
# Retrieve the next LLM task
python -m pipeline.run --next-llm-task
# Validate an LLM task response
python -m pipeline.run --validate PATH
# Simulate failure scenarios
python -m pipeline.run --simulate
# Run an offline dry run
python -m pipeline.run --dry-run

Testing

# Python tests
python -m pytest -q
# JavaScript worker tests
node --test "tests/js/*.test.js"

Development Status

The core production architecture and workflow components have been implemented, and video generation development has begun.

The project is currently undergoing integration, debugging, and end-to-end production verification. The iPad generation connection and media transfer workflow are among the areas being refined.

The goal is to establish a reliable automated production pipeline while maintaining quality checks and human approval at the publishing stage.

Technical Documentation

* DECISIONS.md — Architecture decisions and technical rationale.
* LICENSES.md — Third-party dependencies and asset licence inventory.
* PROGRESS.md — Development progress.

Licensing

Third-party dependency and asset licence information is documented in LICENSES.md.

A project-wide licence has not yet been declared. Reuse and redistribution rights for project code should not be assumed until an appropriate licence is established.

⸻

Studio Autopilot
Built by Rocduert.
