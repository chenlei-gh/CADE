#!/usr/bin/env python3
"""
Strict Text Encoding Regression Tests
=====================================
Verifies that CADE never silently replaces GBK Chinese bytes with U+FFFD / '????'
across utils, cade edit-logic, ChangeSet, diagnostics, refactor, and actions.
"""

import io
import json
import shutil
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

SKILL_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))

import actions
import cade
import diagnostics
import refactor
from changeset import ChangeSet, Patch
from utils import (
    decode_text_strict,
    is_simplified_chinese_path,
    read_text_strict,
    read_text_with_encoding,
    text_encoding_for,
)

total = passed = 0


def ck(label, ok, detail=""):
    global total, passed
    total += 1
    passed += 1 if ok else 0
    s = "PASS" if ok else "FAIL"
    print(f"  [{s}] {label}" + (f" — {detail}" if detail else ""))


def _run_edit_logic(argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = cade.cmd_edit_logic(argv)
    return rc, buf.getvalue()


def main():
    print("=" * 70)
    print("  Strict Text Encoding Regression Tests")
    print("=" * 70)

    tmp_root = Path(tempfile.mkdtemp(prefix="cade_enc_test_"))
    try:
        # ── 1. utils encoding helpers ───────────────────────────────────
        print("\n[1] utils encoding helpers")
        sc_path = tmp_root / "Fw" / "CNext" / "resources" / "msgcatalog" / "Simplified_Chinese" / "Test.CATNls"
        en_path = tmp_root / "Fw" / "CNext" / "resources" / "msgcatalog" / "Test.CATNls"
        ck("is_simplified_chinese_path detects Simplified_Chinese", is_simplified_chinese_path(sc_path))
        ck("is_simplified_chinese_path rejects non-Simplified_Chinese", not is_simplified_chinese_path(en_path))
        ck("text_encoding_for returns gbk for Simplified_Chinese", text_encoding_for(sc_path) == "gbk")
        ck("text_encoding_for returns utf-8 otherwise", text_encoding_for(en_path) == "utf-8")

        gbk_text = 'Title = "装配爆炸";\r\nHelp = "执行爆炸视图";\r\n'
        gbk_bytes = gbk_text.encode("gbk")
        decoded_gbk, enc_gbk = decode_text_strict(gbk_bytes, sc_path)
        ck("decode_text_strict decodes GBK cleanly", decoded_gbk == gbk_text and enc_gbk == "gbk")

        utf8_text = 'Title = "装配爆炸";\r\n'
        utf8_bom_bytes = b"\xef\xbb\xbf" + utf8_text.encode("utf-8")
        decoded_bom, enc_bom = decode_text_strict(utf8_bom_bytes, sc_path)
        ck(
            "decode_text_strict honors UTF-8 BOM even under Simplified_Chinese",
            enc_bom == "utf-8" and decoded_bom.lstrip("\ufeff") == utf8_text,
        )

        bad_bytes = b"\xff\xfe\x80\x81\xfe\xff"
        threw = False
        try:
            decode_text_strict(bad_bytes, sc_path)
        except UnicodeDecodeError:
            threw = True
        ck("decode_text_strict raises UnicodeDecodeError on invalid bytes", threw)

        sc_path.parent.mkdir(parents=True, exist_ok=True)
        sc_path.write_bytes(gbk_bytes)
        norm_text, detected = read_text_with_encoding(sc_path)
        ck(
            "read_text_with_encoding normalizes CRLF to LF",
            detected == "gbk" and "\r" not in norm_text and "装配爆炸" in norm_text,
        )
        ck(
            "read_text_strict matches read_text_with_encoding",
            read_text_strict(sc_path) == norm_text,
        )

        # ── 2. cade.cmd_edit_logic ──────────────────────────────────────
        print("\n[2] cade.cmd_edit_logic")
        ws = tmp_root / "ws"
        rel_nls = "DemoFw/CNext/resources/msgcatalog/Simplified_Chinese/Demo.CATNls"
        nls_target = ws / rel_nls
        nls_target.parent.mkdir(parents=True, exist_ok=True)
        orig_nls = 'Cmd.Title = "原始标题";\r\nCmd.Help = "原始帮助";\r\n'
        orig_nls_bytes = orig_nls.encode("gbk")
        nls_target.write_bytes(orig_nls_bytes)

        # 2a. GBK --content-file -> Simplified_Chinese/*.CATNls
        content_gbk = tmp_root / "new_gbk.txt"
        new_nls = 'Cmd.Title = "原始标题";\r\nCmd.Help = "更新帮助";\r\nCmd.ShortHelp = "新增短提示";\r\n'
        content_gbk.write_bytes(new_nls.encode("gbk"))
        rc, out = _run_edit_logic([
            "--file", rel_nls,
            "--reason", "test gbk content file",
            "--content-file", str(content_gbk),
            "--workspace", str(ws),
        ])
        written_bytes = nls_target.read_bytes()
        written_text = written_bytes.decode("gbk")
        ck(
            "edit-logic GBK --content-file succeeds",
            rc == 0 and json.loads(out)["status"] == "applied",
            out.strip()[:120],
        )
        ck(
            "edit-logic GBK --content-file preserves Chinese with no ???? or CRLF doubling",
            "更新帮助" in written_text and "新增短提示" in written_text
            and "?" not in written_text and b"\r\r\n" not in written_bytes,
        )

        # 2b. UTF-8 --content-file -> Simplified_Chinese/*.CATNls
        content_utf8 = tmp_root / "new_utf8.txt"
        utf8_new = 'Cmd.Title = "UTF8输入标题";\nCmd.Help = "中文说明";\n'
        content_utf8.write_bytes(utf8_new.encode("utf-8"))
        rc, out = _run_edit_logic([
            "--file", rel_nls,
            "--reason", "test utf8 content file",
            "--content-file", str(content_utf8),
            "--workspace", str(ws),
        ])
        written_bytes = nls_target.read_bytes()
        written_text = written_bytes.decode("gbk")
        ck(
            "edit-logic UTF-8 --content-file writes valid GBK without mojibake",
            rc == 0 and "UTF8输入标题" in written_text and "中文说明" in written_text and "?" not in written_text,
        )

        # 2c. Omit --content-file (in-place re-registration of GBK target)
        rc, out = _run_edit_logic([
            "--file", rel_nls,
            "--reason", "re-register gbk target",
            "--workspace", str(ws),
        ])
        rereg_bytes = nls_target.read_bytes()
        rereg_text = rereg_bytes.decode("gbk")
        ck(
            "edit-logic without --content-file preserves GBK target",
            rc == 0 and "UTF8输入标题" in rereg_text and "?" not in rereg_text and b"\r\r\n" not in rereg_bytes,
        )

        # 2d. Invalid bytes in --content-file -> refuse without writing
        before_bad = nls_target.read_bytes()
        content_bad = tmp_root / "bad_bytes.txt"
        content_bad.write_bytes(b"\xff\xfe\x80\x81\xfe\xff")
        rc, out = _run_edit_logic([
            "--file", rel_nls,
            "--reason", "should reject invalid bytes",
            "--content-file", str(content_bad),
            "--workspace", str(ws),
        ])
        ck(
            "edit-logic rejects undecodable --content-file without overwriting target",
            rc == 1 and "error" in out and nls_target.read_bytes() == before_bad,
        )

        # 2e. Non-Simplified_Chinese GBK-only file -> refuse silent transcoding
        rel_other = "DemoFw/CNext/resources/msgcatalog/Other.CATNls"
        other_target = ws / rel_other
        other_gbk_bytes = 'Other.Title = "非中文目录GBK";\r\n'.encode("gbk")
        other_target.write_bytes(other_gbk_bytes)
        rc, out = _run_edit_logic([
            "--file", rel_other,
            "--reason", "must refuse transcode",
            "--workspace", str(ws),
        ])
        ck(
            "edit-logic refuses in-place transcode of non-Simplified_Chinese GBK file",
            rc == 1 and "refusing to silently transcode" in out and other_target.read_bytes() == other_gbk_bytes,
        )
        rc2, out2 = _run_edit_logic([
            "--file", rel_other,
            "--reason", "must refuse overwrite transcode",
            "--content-file", str(content_utf8),
            "--workspace", str(ws),
        ])
        ck(
            "edit-logic refuses --content-file overwrite transcode of non-Simplified_Chinese GBK file",
            rc2 == 1 and "refusing to silently transcode" in out2 and other_target.read_bytes() == other_gbk_bytes,
        )

        # ── 3. ChangeSet backup / patch / rollback ──────────────────────
        print("\n[3] ChangeSet backup, _apply_patch, rollback")
        patch_target = ws / "DemoFw/CNext/resources/msgcatalog/Simplified_Chinese/Patch.CATNls"
        patch_orig = 'A.Title = "旧标题";\r\nB.Title = "保持不变";\r\n'.encode("gbk")
        patch_target.write_bytes(patch_orig)

        cs_patch = ChangeSet(action="test_patch", description="patch gbk nls")
        cs_patch.add_patch(Patch(
            file=patch_target,
            operation="append",
            target="",
            content='C.Title = "新增项";',
        ))
        res_patch = cs_patch.apply(workspace_root=ws)
        patched_bytes = patch_target.read_bytes()
        patched_text = patched_bytes.decode("gbk")
        ck(
            "ChangeSet._apply_patch keeps GBK and avoids CRLF doubling",
            res_patch["status"] == "applied"
            and "保持不变" in patched_text
            and "新增项" in patched_text
            and b"\r\r\n" not in patched_bytes,
        )
        cs_patch.rollback()
        ck("ChangeSet rollback restores patched GBK file byte-identically", patch_target.read_bytes() == patch_orig)

        cs_mod = ChangeSet(action="test_backup", description="backup decodes gbk")
        cs_mod.add_modify(patch_target, 'A.Title = "新标题";\n')
        cs_mod.apply(workspace_root=ws)
        backup_text, backup_raw = cs_mod._backups[str(patch_target)]
        ck(
            "ChangeSet.apply() backup decodes GBK without U+FFFD",
            backup_text is not None and "\ufffd" not in backup_text and "保持不变" in backup_text and backup_raw == patch_orig,
        )
        cs_mod.rollback()
        ck("ChangeSet.rollback() restores modified GBK byte-identically", patch_target.read_bytes() == patch_orig)

        # Simulate raw=None fallback for deleted restoration
        cs_del = ChangeSet(action="test_del_fallback", description="deleted fallback gbk")
        cs_del._deleted_backups[str(patch_target)] = ('Fallback.Title = "回滚中文";\n', None)
        patch_target.unlink()
        cs_del.rollback()
        ck(
            "ChangeSet.rollback() deleted fallback writes GBK for Simplified_Chinese",
            patch_target.read_bytes().decode("gbk").strip() == 'Fallback.Title = "回滚中文";',
        )

        # ── 4. diagnostics.apply_fixplan ────────────────────────────────
        print("\n[4] diagnostics.apply_fixplan on GBK CATNls")
        diag_nls = ws / "DemoFw/CNext/resources/msgcatalog/Simplified_Chinese/Diag.CATNls"
        diag_nls.write_bytes('K1 = "一";\r\nK2 = "二";\r\n'.encode("gbk"))

        def _exec_fp(fp):
            r = diagnostics.apply_fixplan(fp, ws)
            assert r["status"] == "ok", f"apply_fixplan failed: {r}"
            ChangeSet.from_dict(r["changeset"]).apply(workspace_root=ws)

        _exec_fp(diagnostics.FixPlan(
            action=diagnostics.FixAction.APPEND_LINE,
            file=str(diag_nls),
            line='K3 = "三";',
        ))
        ck("diagnostics APPEND_LINE preserves GBK Chinese", "一" in diag_nls.read_bytes().decode("gbk") and "三" in diag_nls.read_bytes().decode("gbk"))

        _exec_fp(diagnostics.FixPlan(
            action=diagnostics.FixAction.INSERT_LINE,
            file=str(diag_nls),
            line='K1_5 = "一点五";',
            after_line='K1 = "一";',
        ))
        ck("diagnostics INSERT_LINE preserves GBK Chinese", "一点五" in diag_nls.read_bytes().decode("gbk"))

        _exec_fp(diagnostics.FixPlan(
            action=diagnostics.FixAction.REPLACE_LINE,
            file=str(diag_nls),
            delete_target='"二"',
            line='"贰"',
        ))
        ck("diagnostics REPLACE_LINE preserves GBK Chinese", "贰" in diag_nls.read_bytes().decode("gbk"))

        _exec_fp(diagnostics.FixPlan(
            action=diagnostics.FixAction.DELETE_LINE,
            file=str(diag_nls),
            delete_target="K1_5",
        ))
        after_del = diag_nls.read_bytes().decode("gbk")
        ck("diagnostics DELETE_LINE preserves remaining GBK Chinese", "K1_5" not in after_del and "贰" in after_del)

        # ── 5. refactor.rename_command ──────────────────────────────────
        print("\n[5] refactor.rename_command on GBK CATNls")
        ref_nls = ws / "DemoFw/CNext/resources/msgcatalog/Simplified_Chinese/Ref.CATNls"
        ref_nls.write_bytes('OldCmd.Title = "旧命令";\r\n'.encode("gbk"))
        dummy_cmd = SimpleNamespace(
            name="OldCmd",
            module_name="Demo.m",
            header=None,
            source=None,
            dialog=None,
            dialog_header=None,
            dialog_source=None,
            all_files=[],
        )
        dummy_fw = SimpleNamespace(
            cnext_dir=lambda: ws / "DemoFw/CNext",
            dictionary_path=lambda: ws / "DemoFw/CNext/code/dictionary/DemoFw.dico",
            catalog_path=lambda: ref_nls,
            modules=[],
        )
        dummy_mod = SimpleNamespace(
            name="Demo.m",
            path=ws / "DemoFw/Demo.m",
            framework=dummy_fw,
            commands=[dummy_cmd],
            workbenches=[],
            imakefile_path=lambda: ws / "DemoFw/Demo.m/Imakefile.mk",
        )
        dummy_fw.modules = [dummy_mod]
        dummy_cmd.module = dummy_mod
        dummy_snap = SimpleNamespace(
            find_command=lambda name, mod_name=None: dummy_cmd if name == "OldCmd" else None,
            get_module=lambda name: dummy_mod,
            get_all_workbenches=lambda: [],
            frameworks=[dummy_fw],
        )
        res_ref = refactor.rename_command(dummy_snap, "Demo.m", "OldCmd", "NewCmd")
        assert res_ref.get("status") in ("pending", "ok"), f"rename_command failed: {res_ref}"
        ChangeSet.from_dict(res_ref["changeset"]).apply(workspace_root=ws)
        ref_after = ref_nls.read_bytes().decode("gbk")
        ck(
            "refactor.rename_command preserves GBK Chinese",
            'NewCmd.Title = "旧命令";' in ref_after and "?" not in ref_after,
            repr(ref_after),
        )

        # ── 6. actions._read_file_bytes_and_text & _queue_nls ───────────
        print("\n[6] actions encoding helpers")
        uncreated_sc = ws / "DemoFw/CNext/resources/msgcatalog/Simplified_Chinese/Staged.CATNls"
        cs_stage = ChangeSet(action="stage_test", description="staged gbk")
        cs_stage.add_create(str(uncreated_sc), 'Staged.Title = "暂存中文";\n')
        raw_s, text_s, enc_s = actions._read_file_bytes_and_text(uncreated_sc, cs_stage)
        ck(
            "actions._read_file_bytes_and_text returns gbk for uncreated Simplified_Chinese file",
            enc_s == "gbk" and raw_s is not None and raw_s.decode("gbk") == text_s,
        )

        queue_target = ws / "DemoFw/CNext/resources/msgcatalog/Simplified_Chinese/Queue.CATNls"
        queue_target.write_bytes('Exist.Title = "已有中文";\r\n'.encode("gbk"))
        cs_q = ChangeSet(action="queue_test", description="queue nls gbk")
        actions._queue_nls(cs_q, queue_target, 'Added.Title = "追加中文";\n', source="test")
        queued_text = cs_q.modified[str(queue_target)]
        ck(
            "actions._queue_nls reads existing GBK without mojibake",
            "已有中文" in queued_text and "追加中文" in queued_text and "\ufffd" not in queued_text,
        )
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)

    print("\n" + "=" * 70)
    print(f"  Result: {passed}/{total} passed")
    print("=" * 70)
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
