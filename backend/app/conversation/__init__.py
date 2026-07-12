"""Conversation package — shared AI conversation pipeline.

Sub-modules
-----------
models.py   Domain models: ConversationContext, ConversationRequest,
            ConversationResponse, StreamChunk, MessageRole.
service.py  ConversationService — runtime + memory + prompt integration.

Public API::

    from app.conversation import (
        ConversationService,
        ConversationContext,
        ConversationRequest,
        ConversationResponse,
        ConversationStatus,
        MessageRole,
        StreamChunk,
    )
"""

from app.conversation.models import (
    ConversationContext,
    ConversationMessage,
    ConversationRequest,
    ConversationResponse,
    ConversationStatus,
    MessageRole,
    StreamChunk,
)
from app.conversation.service import ConversationService

__all__ = [
    "ConversationContext",
    "ConversationMessage",
    "ConversationRequest",
    "ConversationResponse",
    "ConversationService",
    "ConversationStatus",
    "MessageRole",
    "StreamChunk",
]
