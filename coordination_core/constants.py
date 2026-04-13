from __future__ import annotations

from pathlib import Path

# Centralize cross-script identifiers and repo-relative paths here so new
# project-level behavior can change one place instead of drifting across
# supervisor/worker/Gemini entrypoints.
API_CONTRACT_DOCUMENT_ID = "api-contract"
BACKEND_IMPLEMENTATION_DOCUMENT_ID = "backend-implementation-plan"
FRONTEND_IMPLEMENTATION_DOCUMENT_ID = "frontend-implementation-plan"
INTEGRATION_REVIEW_DOCUMENT_ID = "integration-review-package"

PRIMARY_PROJECT_NAME = "voice-assistant"
DEFAULT_BLUEPRINT_NAME = "coordination_protocol"
VOICE_ASSISTANT_BLUEPRINT_NAME = "voice_assistant"

BACKEND_CONTRACT_TASK_TITLE = "Implement backend API contract draft"
FRONTEND_CONTRACT_TASK_TITLE = "Implement frontend API contract draft review"
BACKEND_IMPLEMENTATION_TASK_TITLE = "Implement backend endpoints from shared API contract"
FRONTEND_IMPLEMENTATION_TASK_TITLE = "Implement frontend client from shared API contract"
FRONTEND_AGENTIC_FOLLOWUP_SUFFIX = " [agentic follow-up]"

VOICE_ASSISTANT_BACKEND_CONTRACT_TASK_TITLE = "Draft voice assistant backend contract"
VOICE_ASSISTANT_FRONTEND_CONTRACT_TASK_TITLE = "Review voice assistant frontend contract"
VOICE_ASSISTANT_BACKEND_IMPLEMENTATION_TASK_TITLE = "Implement voice assistant backend service"
VOICE_ASSISTANT_FRONTEND_IMPLEMENTATION_TASK_TITLE = "Implement voice assistant client SDK"
VOICE_ASSISTANT_FRONTEND_HTML_TASK_TITLE = "Propose voice assistant frontend HTML shell"
VOICE_ASSISTANT_FRONTEND_CSS_TASK_TITLE = "Propose voice assistant frontend CSS file only"
VOICE_ASSISTANT_FRONTEND_JS_TASK_TITLE = "Propose voice assistant frontend JS behavior file only"

REPO_ROOT = Path(__file__).resolve().parent.parent
GENERATED_DIR = REPO_ROOT / "generated"
AGENTIC_PROPOSAL_DIR = GENERATED_DIR / "agentic" / "proposals"

BACKEND_CODE_ARTIFACT_PATH = GENERATED_DIR / "backend_api.py"
NOTES_BACKEND_CODE_ARTIFACT_PATH = GENERATED_DIR / "notes_backend.py"
FRONTEND_CODE_ARTIFACT_PATH = GENERATED_DIR / "frontend_client.ts"
VOICE_ASSISTANT_BACKEND_CODE_ARTIFACT_PATH = GENERATED_DIR / "voice_assistant_service.py"
VOICE_ASSISTANT_CLIENT_CODE_ARTIFACT_PATH = GENERATED_DIR / "src" / "client" / "VoiceAssistantClient.ts"
