# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
Test that provider instruction correctly instructs LLM.
"""

from openviking.session.memory.session_extract_context_provider import SessionExtractContextProvider


class TestProviderInstruction:
    """Test the provider instruction contains correct instructions."""

    def test_instruction_contains_read_before_edit_instructions(self):
        """Test that instruction explicitly tells LLM to read files before editing."""
        # Create provider with mock messages
        mock_messages = []
        provider = SessionExtractContextProvider(messages=mock_messages)

        instruction = provider.instruction()

        # Check for critical instructions
        assert (
            "Before editing ANY existing memory file, you MUST first read its complete content"
            in instruction
        )
        assert (
            "ONLY read URIs that are explicitly listed in ls tool results or returned by previous tool calls"
            in instruction
        )

    def test_instruction_lists_all_memory_types_not_only_entities_events(self):
        """Test that instruction references full schema, not only entities/events."""
        provider = SessionExtractContextProvider(messages=[])

        instruction = provider.instruction()

        assert "## Memory types" in instruction
        assert "JSON Schema below defines **all** memory types" in instruction
        assert "`profile`" in instruction
        assert "`preferences`" in instruction
        assert "do not treat extraction as limited to any single type" in instruction
        assert "## entities and events (quotas)" in instruction
        assert "one new file per distinct date anchor" in instruction
        assert "## Timeline" in instruction
        assert "at least one** `events` item" in instruction
        assert "never** update or delete past events" in instruction
        assert "Memory types (entities vs events)" not in instruction
        assert "strongly prefer" not in instruction
        assert "When unsure" not in instruction

    def test_instruction_contains_output_language(self):
        """Test that instruction includes the output language setting."""
        provider = SessionExtractContextProvider(messages=[])

        instruction = provider.instruction()

        assert "Target Output Language" in instruction
        assert "All memory content MUST be written in" in instruction
