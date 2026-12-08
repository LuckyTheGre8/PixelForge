Read the entire `agents.md` and inspect the existing Image WebP Workflow project.
Project_Name = "PixelForge".

Your first task is to audit the existing implementation, identify bugs and architectural weaknesses, and produce a prioritized implementation plan.

Do not rewrite everything blindly.

Prioritize:
1. Protecting source images.
2. Preventing repeated lossy WebP recompression.
3. Smart image classification and encoding.
4. Reliable filesystem event handling and debouncing.
5. Crash recovery and idempotent processing.
6. Automated tests on Windows and Linux.

Implement improvements incrementally, with separate logical Git commits and tests for every milestone.

Keep the incoming → processing → output architecture.

Do not introduce cloud dependencies or upload images anywhere.

Wait until the initial audit and implementation plan are complete before starting major architectural changes.