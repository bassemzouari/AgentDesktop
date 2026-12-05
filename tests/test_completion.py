"""Unit tests for the owned-job completion policy using synthetic API results."""
import ctypes as C
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import agent_desktop as launcher

@unittest.skipUnless(os.name == "nt" and C.sizeof(C.c_void_p) == 8,
                     "64-bit Windows ABI")
class AbiTests(unittest.TestCase):
    def test_win32_job_layouts(self):
        self.assertEqual(C.sizeof(launcher.BASIC_ACCOUNTING), 48)
        self.assertEqual(launcher.BASIC_ACCOUNTING.ActiveProcesses.offset, 40)
        self.assertEqual(C.sizeof(launcher.EXTENDED_LIMITS), 144)


class CompletionTests(unittest.TestCase):
    def test_completed_job_needs_no_termination(self):
        api=Mock()
        with patch.object(launcher,"active_processes",side_effect=[0,0]):
            self.assertEqual(launcher.finish_job(api,1,7),7)
        api.TerminateJobObject.assert_not_called()

    def test_termination_and_bounded_confirmation(self):
        api=Mock()
        with patch.object(launcher,"active_processes",side_effect=[2,2,1,0]), \
             patch.object(launcher.time,"sleep") as pause:
            self.assertEqual(launcher.finish_job(api,1,124),124)
        api.TerminateJobObject.assert_called_once_with(1,124)
        self.assertEqual(pause.call_count,2)

    def test_cleanup_timeout_is_not_reported_as_success(self):
        api=Mock()
        with patch.object(launcher,"active_processes",return_value=1), \
             patch.object(launcher.time,"monotonic",side_effect=[0,6]):
            with self.assertRaisesRegex(OSError,"cleanup could not be confirmed"):
                launcher.finish_job(api,1,124)
        api.TerminateJobObject.assert_called_once_with(1,124)

    def test_termination_failure_is_reported(self):
        api=Mock()
        api.TerminateJobObject.return_value=False
        with patch.object(launcher,"active_processes",return_value=1):
            with self.assertRaises(OSError):
                launcher.finish_job(api,1,124)

    def test_accounting_query_failure_is_reported(self):
        api=Mock()
        api.QueryInformationJobObject.return_value=False
        with self.assertRaises(OSError):
            launcher.active_processes(api,1)

    def test_accounting_reads_active_count(self):
        api=Mock()
        def query(job,kind,buffer,length,returned):
            self.assertEqual((job,kind,length),(1,1,C.sizeof(launcher.BASIC_ACCOUNTING)))
            C.cast(buffer,C.POINTER(launcher.BASIC_ACCOUNTING)).contents.ActiveProcesses=3
            return True
        api.QueryInformationJobObject.side_effect=query
        self.assertEqual(launcher.active_processes(api,1),3)

class ExecutableTests(unittest.TestCase):
    def test_alias_refused(self):
        with patch.object(launcher.shutil,"which",return_value="fixture.exe"), \
             patch.object(launcher.os,"lstat",return_value=Mock(st_reparse_tag=0x8000001B)):
            with self.assertRaisesRegex(ValueError,"aliases"):
                launcher.resolve_executable("fixture.exe")

    def test_batch_refused(self):
        with patch.object(launcher.shutil,"which",return_value="fixture.cmd"):
            with self.assertRaisesRegex(ValueError,"batch"):
                launcher.resolve_executable("fixture.cmd")

    def test_missing_refused(self):
        with patch.object(launcher.shutil,"which",return_value=None):
            with self.assertRaises(FileNotFoundError):
                launcher.resolve_executable("missing.exe")
