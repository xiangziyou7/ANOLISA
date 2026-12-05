"""Tests for hermes plugin __init__ module (hooks + register)."""

from unittest.mock import MagicMock, PropertyMock, patch

import pytest

from hermes.checkpoint_manager import CheckpointManager, CheckpointResult, CommandOutput
from hermes.config import HermesPluginConfig

# ---------------------------------------------------------------------------
# _cwd_inside_workspace
# ---------------------------------------------------------------------------


class TestCwdInsideWorkspace:
    @patch("hermes.checkpoint_manager.os.getcwd", return_value="/ws/subdir")
    def test_inside(self, _):
        from hermes.checkpoint_manager import cwd_inside_workspace
        inside, cwd = cwd_inside_workspace("/ws")
        assert inside is True
        assert cwd == "/ws/subdir"

    @patch("hermes.checkpoint_manager.os.getcwd", return_value="/ws")
    def test_exact_match(self, _):
        from hermes.checkpoint_manager import cwd_inside_workspace
        inside, _ = cwd_inside_workspace("/ws")
        assert inside is True

    @patch("hermes.checkpoint_manager.os.getcwd", return_value="/other")
    def test_outside(self, _):
        from hermes.checkpoint_manager import cwd_inside_workspace
        inside, _ = cwd_inside_workspace("/ws")
        assert inside is False

    @patch("hermes.checkpoint_manager.os.getcwd", side_effect=FileNotFoundError)
    def test_getcwd_fails(self, _):
        from hermes.checkpoint_manager import cwd_inside_workspace
        inside, cwd = cwd_inside_workspace("/ws")
        assert inside is False
        assert cwd == ""


class TestCwdInsideWorkspaceReason:
    def test_format(self):
        from hermes.checkpoint_manager import cwd_inside_workspace_reason
        msg = cwd_inside_workspace_reason("/ws/sub", "/ws")
        assert "cwd=" in msg
        assert "workspace=" in msg
        assert "inode" in msg


# ---------------------------------------------------------------------------
# _on_pre_llm_call
# ---------------------------------------------------------------------------


class TestOnPreLlmCall:
    def test_captures_message(self):
        import hermes as h
        with patch.dict(h._last_user_messages, clear=True):
            h._on_pre_llm_call(user_message="hello world", session_id="capture")
            assert h._last_user_messages == {"capture": "hello world"}


# ---------------------------------------------------------------------------
# _on_session_end
# ---------------------------------------------------------------------------


class TestOnSessionEnd:
    @patch("hermes.get_manager")
    def test_skips_when_auto_disabled(self, mock_get_mgr):
        cfg = HermesPluginConfig(workspace="/ws", auto_checkpoint=False)
        mgr = MagicMock(spec=CheckpointManager)
        type(mgr).config = PropertyMock(return_value=cfg)
        mgr.take_rollback_workspaces.return_value = set()
        mock_get_mgr.return_value = mgr
        import hermes as h
        h._on_session_end()
        mgr.create_checkpoint.assert_not_called()

    @patch("hermes.get_manager")
    def test_truncates_long_message(self, mock_get_mgr):
        cfg = HermesPluginConfig(workspace="/ws", auto_checkpoint=True)
        mgr = MagicMock(spec=CheckpointManager)
        type(mgr).config = PropertyMock(return_value=cfg)
        mgr.take_rollback_workspaces.return_value = set()
        mgr.advance_turn.return_value = 1
        mgr.create_checkpoint.return_value = CheckpointResult(
            success=True, message="ok", snapshot="s1"
        )
        mock_get_mgr.return_value = mgr

        import hermes as h
        h._on_pre_llm_call(user_message="x" * 200, session_id="truncate")
        h._on_session_end(session_id="truncate")

        call_kwargs = mgr.create_checkpoint.call_args[1]
        assert call_kwargs["message"] == "x" * 80 + "..."

    @patch("hermes.get_manager")
    def test_empty_message_fallback(self, mock_get_mgr):
        cfg = HermesPluginConfig(workspace="/ws", auto_checkpoint=True)
        mgr = MagicMock(spec=CheckpointManager)
        type(mgr).config = PropertyMock(return_value=cfg)
        mgr.take_rollback_workspaces.return_value = set()
        mgr.advance_turn.return_value = 1
        mgr.create_checkpoint.return_value = CheckpointResult(
            success=True, message="ok", snapshot="s1"
        )
        mock_get_mgr.return_value = mgr

        import hermes as h
        h._on_pre_llm_call(user_message="", session_id="empty")
        h._on_session_end(session_id="empty")

        call_kwargs = mgr.create_checkpoint.call_args[1]
        assert call_kwargs["message"] == "agent turn"

    def test_interleaved_sessions_keep_isolated_checkpoint_messages(self) -> None:
        import hermes as h

        mgr = CheckpointManager(HermesPluginConfig(workspace="/ws", auto_checkpoint=True))
        with (
            patch.object(h, "get_manager", return_value=mgr),
            patch.object(
                mgr, "create_checkpoint", return_value=CheckpointResult(True, "ok")
            ) as save,
        ):
            h._on_pre_llm_call("alpha task", "session-A")
            h._on_pre_llm_call("beta task", "session-B")
            h._on_session_end("session-A")
            h._on_session_end("session-B")
            h._on_session_end("session-A")

        assert [call.kwargs["message"] for call in save.call_args_list] == [
            "alpha task",
            "beta task",
            "agent turn",
        ]

    def test_skipped_checkpoint_clears_session_message(self) -> None:
        import hermes as h

        mgr = CheckpointManager(HermesPluginConfig(workspace="/ws", auto_checkpoint=False))
        with (
            patch.object(h, "get_manager", return_value=mgr),
            patch.object(
                mgr, "create_checkpoint", return_value=CheckpointResult(True, "ok")
            ) as save,
        ):
            h._on_pre_llm_call("stale message", "skipped-session")
            h._on_session_end("skipped-session")
            save.assert_not_called()
            mgr.set_auto_checkpoint(True)
            h._on_session_end("skipped-session")

        assert save.call_args.kwargs["message"] == "agent turn"

    @pytest.mark.parametrize(
        "hook_kwargs",
        [
            {},
            {"session_id": ""},
            {"session_id": None},
            {"session_id": 123},
            {"session_id": ["unhashable"]},
        ],
    )
    def test_unattributed_turns_do_not_share_messages(
        self, hook_kwargs: dict[str, object]
    ) -> None:
        import hermes as h

        mgr = CheckpointManager(HermesPluginConfig(workspace="/ws", auto_checkpoint=True))
        with (
            patch.object(h, "get_manager", return_value=mgr),
            patch.object(
                mgr, "create_checkpoint", return_value=CheckpointResult(True, "ok")
            ) as save,
            patch.dict(h._last_user_messages, clear=True),
        ):
            h._on_pre_llm_call("first unattributed turn", **hook_kwargs)
            h._on_pre_llm_call("second unattributed turn", **hook_kwargs)
            assert h._last_user_messages == {}
            h._on_session_end(**hook_kwargs)
            h._on_session_end(**hook_kwargs)

        assert [call.kwargs["message"] for call in save.call_args_list] == [
            "agent turn",
            "agent turn",
        ]


# ---------------------------------------------------------------------------
# _on_session_start
# ---------------------------------------------------------------------------


class TestOnSessionStart:
    @patch("hermes.get_manager")
    def test_skips_when_auto_disabled(self, mock_get_mgr):
        cfg = HermesPluginConfig(workspace="/ws", auto_checkpoint=False)
        mgr = MagicMock(spec=CheckpointManager)
        type(mgr).config = PropertyMock(return_value=cfg)
        mock_get_mgr.return_value = mgr
        import hermes as h
        h._on_session_start()
        mgr.init_workspace.assert_not_called()

    @patch("hermes.get_manager")
    def test_disables_when_no_workspace(self, mock_get_mgr):
        cfg = HermesPluginConfig(workspace="", auto_checkpoint=True)
        mgr = MagicMock(spec=CheckpointManager)
        type(mgr).config = PropertyMock(return_value=cfg)
        mock_get_mgr.return_value = mgr
        import hermes as h
        h._on_session_start()
        mgr.set_auto_checkpoint.assert_called_once_with(False)

    @patch("hermes.checkpoint_manager.os.getcwd", return_value="/ws/sub")
    @patch("hermes.get_manager")
    def test_disables_when_cwd_inside_workspace(self, mock_get_mgr, _):
        cfg = HermesPluginConfig(workspace="/ws", auto_checkpoint=True)
        mgr = MagicMock(spec=CheckpointManager)
        type(mgr).config = PropertyMock(return_value=cfg)
        mock_get_mgr.return_value = mgr
        import hermes as h
        h._on_session_start()
        mgr.set_auto_checkpoint.assert_called_once_with(False)

    @patch("hermes.checkpoint_manager.os.getcwd", return_value="/other")
    @patch("hermes.get_manager")
    def test_init_failure(self, mock_get_mgr, _):
        cfg = HermesPluginConfig(workspace="/ws", auto_checkpoint=True)
        mgr = MagicMock(spec=CheckpointManager)
        type(mgr).config = PropertyMock(return_value=cfg)
        mgr.init_workspace.return_value = CommandOutput(exit_code=1, stdout="", stderr="fail")
        mock_get_mgr.return_value = mgr
        import hermes as h
        h._on_session_start()
        mgr.create_checkpoint.assert_not_called()

    @patch("hermes.checkpoint_manager.os.getcwd", return_value="/other")
    @patch("hermes.get_manager")
    def test_success(self, mock_get_mgr, _):
        cfg = HermesPluginConfig(workspace="/ws", auto_checkpoint=True)
        mgr = MagicMock(spec=CheckpointManager)
        type(mgr).config = PropertyMock(return_value=cfg)
        mgr.init_workspace.return_value = CommandOutput(exit_code=0, stdout="ok", stderr="")
        mgr.create_checkpoint.return_value = CheckpointResult(
            success=True, message="ok", snapshot="s1"
        )
        mock_get_mgr.return_value = mgr
        import hermes as h
        h._on_session_start()
        mgr.create_checkpoint.assert_called_once()


# ---------------------------------------------------------------------------
# register
# ---------------------------------------------------------------------------


class TestRegister:
    def test_registers_hooks_and_tools(self):
        import hermes as h
        ctx = MagicMock()
        h.register(ctx)
        assert ctx.register_hook.call_count == 3
        assert ctx.register_tool.call_count == 7
