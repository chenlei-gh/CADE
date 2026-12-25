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
        legacy_zh_path = tmp_root / "Fw" / "CNext" / "resources" / "msgcatalog" / "Chinese" / "Test.CATNls"
        ck("is_simplified_chinese_path detects legacy Chinese dir", is_simplified_chinese_path(legacy_zh_path))
        ck("text_encoding_for returns gbk for legacy Chinese dir", text_encoding_for(legacy_zh_path) == "gbk")
        ck("is_simplified_chinese_path rejects non-Simplified_Chinese", not is_simplified_chinese_path(en_path))
        ck("text_encoding_for returns gbk for Simplified_Chinese", text_encoding_for(sc_path) == "gbk")
        ck("text_encoding_for returns utf-8 otherwise", text_encoding_for(en_path) == "utf-8")

        wb_tpl = SKILL_ROOT / "templates" / "workbench" / "resources" / "Simplified_Chinese" / "Workbench.CATNls"
        wb_tpl_text = wb_tpl.read_text(encoding="utf-8")
        try:
            wb_tpl_text.encode("gbk", errors="strict")
            wb_tpl_ok = True
        except UnicodeEncodeError:
            wb_tpl_ok = False
        ck("Workbench.CATNls template encodes strictly as GBK", wb_tpl_ok)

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

        # ── cmd_edit_logic pre-edit baseline & postcondition failure gate ──
        el_rel = "DemoFw/CNext/resources/msgcatalog/Simplified_Chinese/EditLogicCheck.CATNls"
        el_target = ws / el_rel
        el_target.parent.mkdir(parents=True, exist_ok=True)
        el_target.write_bytes('Orig.Title = "原始中文";\r\n'.encode("gbk"))
        el_content = ws / "el_update.CATNls"
        el_content.write_bytes('Orig.Title = "更新中文";\r\n'.encode("gbk"))

        el_buf = io.StringIO()
        el_args = [
            "--file", el_rel,
            "--reason", "baseline check",
            "--content-file", str(el_content),
            "--workspace", str(ws),
        ]
        with redirect_stdout(el_buf):
            el_rc = cade.cmd_edit_logic(el_args)
        el_payload = json.loads(el_buf.getvalue())
        el_prov = el_payload.get("provenance") or {}
        ck(
            "cade.cmd_edit_logic records pre-edit baseline (classified as modified)",
            el_rc == 0
            and el_payload.get("status") == "applied"
            and el_prov.get("actual_changes", {}).get(el_rel) == "modified",
            detail=f"rc={el_rc}, actual={el_prov.get('actual_changes')}",
        )

        # Postcondition failure must return non-zero and must NOT write an intent file
        fail_ws = Path(tempfile.mkdtemp(prefix="cade_el_fail_"))
        try:
            fail_rel = "DemoFw/CNext/resources/msgcatalog/Simplified_Chinese/FailCheck.CATNls"
            fail_target = fail_ws / fail_rel
            fail_target.parent.mkdir(parents=True, exist_ok=True)
            fail_target.write_bytes('Keep.Title = "保持中文";\r\n'.encode("gbk"))
            fail_content = fail_ws / "fail_update.CATNls"
            fail_content.write_bytes('Keep.Title = "新中文";\r\n'.encode("gbk"))

            orig_apply = ChangeSet.apply

            def _fake_apply(self, *args, **kwargs):
                return {
                    "status": "applied",
                    "rollback_id": "rb_fake_fail",
                    "verification": {"status": "failed", "reason": "simulated"},
                }

            ChangeSet.apply = _fake_apply
            try:
                fail_buf = io.StringIO()
                fail_args = [
                    "--file", fail_rel,
                    "--reason", "postcondition fail gate",
                    "--content-file", str(fail_content),
                    "--workspace", str(fail_ws),
                ]
                with redirect_stdout(fail_buf):
                    fail_rc = cade.cmd_edit_logic(fail_args)
            finally:
                ChangeSet.apply = orig_apply
            fail_payload = json.loads(fail_buf.getvalue())
            intent_dir = fail_ws / ".cade" / "intent"
            intent_files = list(intent_dir.glob("*.json")) if intent_dir.exists() else []
            ck(
                "cade.cmd_edit_logic blocks on verification failure without writing intent",
                fail_rc == 1
                and fail_payload.get("status") == "error"
                and "postcondition" in fail_payload.get("message", "")
                and len(intent_files) == 0,
                detail=f"rc={fail_rc}, payload={fail_payload}, intents={intent_files}",
            )
        finally:
            shutil.rmtree(fail_ws, ignore_errors=True)

        # ChangeSet must reject unencodable GBK chars (e.g. emoji) without replacing with '?' or truncating target
        emoji_target = ws / "DemoFw/CNext/resources/msgcatalog/Simplified_Chinese/EmojiCheck.CATNls"
        emoji_orig = 'Keep.Title = "保留中文";\r\n'.encode("gbk")
        emoji_target.write_bytes(emoji_orig)
        cs_emoji = ChangeSet(action="emoji_reject_test", description="reject emoji in gbk")
        cs_emoji.add_modify(str(emoji_target), 'Keep.Title = "⚠ 不允许替换";\n')
        res_emoji = cs_emoji.apply(workspace_root=ws)
        ck(
            "ChangeSet.apply rejects unencodable GBK char without replacing or truncating",
            res_emoji.get("status") != "applied" and emoji_target.read_bytes() == emoji_orig,
            detail=f"status={res_emoji.get('status')}, bytes={emoji_target.read_bytes()!r}",
        )

        # ── 7. Deep audit regression checks ──────────────────────────────
        print("\n[7] Deep audit regression checks")

        # 7.1 generator.py writes Simplified_Chinese/*.CATNls as strict GBK (not UTF-8)
        import generator as gen_mod
        gen_out = tmp_root / "gen_out"
        gen_out.mkdir(parents=True, exist_ok=True)
        tg = gen_mod.TemplateGenerator()
        tg.templates_dir = SKILL_ROOT / "templates"
        gen_res = tg._gen_from_dir("command", "MyCmd", gen_out, None, "MyFw", "MyMod.m")
        gen_zh = list(gen_out.rglob("Simplified_Chinese/*.CATNls"))
        gen_zh_ok = False
        if gen_res.get("status") == "success" and gen_zh:
            raw_zh = gen_zh[0].read_bytes()
            try:
                decoded_zh = raw_zh.decode("gbk", errors="strict")
                # Verify it is GBK bytes, NOT UTF-8 bytes
                try:
                    raw_zh.decode("utf-8", errors="strict")
                    is_utf8 = True
                except UnicodeDecodeError:
                    is_utf8 = False
                gen_zh_ok = ("命令" in decoded_zh) and (not is_utf8)
            except UnicodeDecodeError:
                gen_zh_ok = False
        ck("generator._gen_from_dir writes Simplified_Chinese CATNls as GBK", gen_zh_ok, str(gen_zh))

        # 7.2 generator._gen_root_files does not emit duplicate .h entries
        root_tpl = tmp_root / "root_tpl"
        root_tpl.mkdir(parents=True, exist_ok=True)
        (root_tpl / "Widget.h").write_text("// header\n", encoding="utf-8")
        (root_tpl / "Widget.cpp").write_text("// source\n", encoding="utf-8")
        tg_root = gen_mod.TemplateGenerator()
        tg_root.templates_dir = root_tpl
        root_out = tmp_root / "root_out"
        root_out.mkdir(parents=True, exist_ok=True)
        root_res = tg_root._gen_root_files("Widget", "MyWidget", root_out, "MyFw", "MyMod.m")
        gen_files = root_res.get("generated_files", [])
        ck(
            "generator._gen_root_files emits each extension only once",
            len(gen_files) == len(set(gen_files)) == 2,
            str(gen_files),
        )

        # 7.3 ChangeSet.rollback() fallback text encode error does not truncate existing file
        rb_target = ws / "DemoFw/CNext/resources/msgcatalog/Simplified_Chinese/RbNoTrunc.CATNls"
        rb_orig = 'Keep.Title = "回滚保护";\r\n'.encode("gbk")
        rb_target.write_bytes(rb_orig)
        cs_rb = ChangeSet(action="rb_no_trunc", description="unencodable fallback")
        cs_rb._backups[str(rb_target)] = ('Bad.Title = "⚠";\n', None)
        rb_res = cs_rb.rollback()
        ck(
            "ChangeSet.rollback() does not truncate file on GBK encode error",
            rb_res["status"] == "rollback_partial" and rb_target.read_bytes() == rb_orig,
            f"status={rb_res['status']}, bytes={rb_target.read_bytes()!r}",
        )

        # 7.4 check_nls_conventions skips .caa_backups/ for hardcoded SetTitle
        tools_dir = str(SKILL_ROOT / "tools")
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)
        import check_nls_conventions as nls_conv
        nls_ws = tmp_root / "nls_ws"
        bak_src = nls_ws / ".caa_backups" / "Fw.edu" / "BakMod.m" / "src"
        bak_src.mkdir(parents=True, exist_ok=True)
        (bak_src / "BakDlg.cpp").write_text('#include "CATDlgDialog.h"\nSetTitle("Hard");\n', encoding="utf-8")
        real_src = nls_ws / "Fw.edu" / "RealMod.m" / "src"
        real_src.mkdir(parents=True, exist_ok=True)
        (real_src / "RealDlg.cpp").write_text('#include "CATDlgDialog.h"\nSetTitle("Real");\n', encoding="utf-8")
        scan_res = nls_conv.scan_workspace(nls_ws)
        st_files = [Path(x["file"]).name for x in scan_res["hardcoded_settitle"]]
        ck(
            "check_nls_conventions skips .caa_backups/ for hardcoded SetTitle",
            st_files == ["RealDlg.cpp"],
            str(st_files),
        )

        # 7.5 intents/objects.py: <codeFramework> support & READ_FAILED handling
        import intents.objects as obj_mod
        code_xml = '<?xml version="1.0"?>\n<codeFramework xmlns="http://www.3ds.ic">\n  <prerequisite name="System" access="Public" />\n</codeFramework>\n'
        updated_code_xml = obj_mod._add_prerequisites(code_xml, ("Visualization",))
        ck(
            "objects._add_prerequisites supports <codeFramework>",
            updated_code_xml is not None and 'name="Visualization"' in updated_code_xml,
            repr(updated_code_xml),
        )

        bad_fw_dir = tmp_root / "BadFw.edu"
        bad_mod_dir = bad_fw_dir / "BadMod.m"
        bad_mod_dir.mkdir(parents=True, exist_ok=True)
        bad_imake = bad_mod_dir / "Imakefile.mk"
        bad_imake.write_bytes(b"\xff\xfe\x80\x81\xfe\xff")
        bad_fw = SimpleNamespace(
            name="BadFw.edu",
            path=bad_fw_dir,
            cnext_dir=lambda: bad_fw_dir / "CNext",
            dictionary_path=lambda: bad_fw_dir / "CNext" / "code" / "dictionary" / "BadFw.dico",
            identitycard_path=lambda: bad_fw_dir / "IdentityCard" / "IdentityCard.xml",
        )
        bad_mod = SimpleNamespace(
            name="BadMod.m",
            path=bad_mod_dir,
            framework=bad_fw,
            imakefile_path=lambda: bad_imake,
            local_interfaces_dir=lambda: bad_mod_dir / "LocalInterfaces",
            src_dir_path=lambda: bad_mod_dir / "src",
        )
        bad_snap = SimpleNamespace(
            find_module=lambda name, fw=None: bad_mod,
            get_module=lambda name, fw=None: bad_mod,
            find_framework=lambda name: bad_fw,
            get_framework=lambda name: bad_fw,
            frameworks=[bad_fw],
        )
        bad_ctx = SimpleNamespace(snapshot=bad_snap, refresh=lambda: None, workspace=tmp_root)
        orig_ltr = sys.modules.get("late_type_resolver")
        orig_val_mod = obj_mod.validate_module
        sys.modules["late_type_resolver"] = SimpleNamespace(
            LateTypeResolver=lambda: SimpleNamespace(
                describe=lambda t: {"is_late_type": True}
            )
        )
        obj_mod.validate_module = lambda ctx, module, fw=None: {"status": "ok"}
        try:
            bad_ext_res = obj_mod.create_extension(
                bad_ctx, "MyExt", "MyTarget", "BadMod.m", implements=["CATI3DGeoVisu"]
            )
        finally:
            obj_mod.validate_module = orig_val_mod
            if orig_ltr is None:
                sys.modules.pop("late_type_resolver", None)
            else:
                sys.modules["late_type_resolver"] = orig_ltr
        ck(
            "objects.create_extension returns READ_FAILED on corrupt Imakefile",
            bad_ext_res.get("status") == "error" and bad_ext_res.get("reason_code") == "READ_FAILED",
            repr(bad_ext_res),
        )

        # 7.6 build.py module resolution and scoping helpers
        import build as build_mod
        b_ws = tmp_root / "build_ws"
        (b_ws / "Alpha.edu" / "ModA.m").mkdir(parents=True, exist_ok=True)
        (b_ws / "Beta.edu" / "ModB.m").mkdir(parents=True, exist_ok=True)
        p_ok, e_ok = build_mod._resolve_target_module_path(b_ws, "ModA")
        p_miss, e_miss = build_mod._resolve_target_module_path(b_ws, "Missing")
        (b_ws / "Beta.edu" / "ModA.m").mkdir(parents=True, exist_ok=True)
        p_amb, e_amb = build_mod._resolve_target_module_path(b_ws, "ModA")
        ck(
            "build._resolve_target_module_path handles unique, missing, ambiguous",
            p_ok is not None and e_ok is None
            and p_miss is None and "not found" in (e_miss or "")
            and p_amb is None and "ambiguous" in (e_amb or ""),
            f"ok={p_ok}, miss={e_miss}, amb={e_amb}",
        )
        ck(
            "build._scope_mkmk_options_to_module drops -a without positional module arg",
            build_mod._scope_mkmk_options_to_module("-u -a", "ModA.m") == "-u",
            build_mod._scope_mkmk_options_to_module("-u -a", "ModA.m"),
        )

        # 7.7 cade.py _kernel_rc, cmd_fix/cmd_validate ws forwarding, and --help handling
        ck(
            "cade._kernel_rc returns 1 on error/failed/blocked and 0 on ok",
            cade._kernel_rc({"status": "error"}) == 1
            and cade._kernel_rc({"status": "failed"}) == 1
            and cade._kernel_rc({"status": "blocked"}) == 1
            and cade._kernel_rc({"status": "ok"}) == 0
            and cade._kernel_rc({"status": "needs_clarification"}) == 0,
        )
        seen_calls = []
        orig_kernel = cade._kernel
        cade._kernel = lambda mode, text, **kw: (seen_calls.append((mode, text, kw)) or {"status": "error", "message": "boom"})
        try:
            with redirect_stdout(io.StringIO()):
                fix_rc = cade.cmd_fix([str(b_ws)])
                val_rc = cade.cmd_validate([str(b_ws)])
        finally:
            cade._kernel = orig_kernel
        ck(
            "cade.cmd_fix & cmd_validate forward workspace and return non-zero on error",
            fix_rc == 1 and val_rc == 1
            and len(seen_calls) == 2
            and seen_calls[0][2].get("workspace") == str(b_ws)
            and seen_calls[1][2].get("workspace") == str(b_ws),
            str(seen_calls),
        )

        # 7.8 check_intent._is_self_repo rejects *.edu workspaces even if SKILL_ROOT matches
        import check_intent as ci_mod
        fake_caa_ws = tmp_root / "fake_caa_ws"
        fake_skill = fake_caa_ws / ".agents" / "skills" / "catia-caa-dev"
        fake_skill.mkdir(parents=True, exist_ok=True)
        (fake_caa_ws / "Demo.edu").mkdir(parents=True, exist_ok=True)
        orig_sr = ci_mod.SKILL_ROOT
        ci_mod.SKILL_ROOT = fake_skill
        try:
            rejected = not ci_mod._is_self_repo(fake_caa_ws)
        finally:
            ci_mod.SKILL_ROOT = orig_sr
        ck("check_intent._is_self_repo rejects CAA workspace with *.edu", rejected)

        # 7.9 kernel.ALLOWED_BUILD_OPTIONS drops invalid -n and unverified -c
        import kernel as kernel_mod
        ck(
            "kernel.ALLOWED_BUILD_OPTIONS excludes -n and -c",
            "-n" not in kernel_mod.ALLOWED_BUILD_OPTIONS
            and "-c" not in kernel_mod.ALLOWED_BUILD_OPTIONS
            and "-a -nobuild" in kernel_mod.ALLOWED_BUILD_OPTIONS,
            str(sorted(kernel_mod.ALLOWED_BUILD_OPTIONS)),
        )

        # 7.10 check_nls_conventions ignores pure symbols & version literals, keeps real labels/acronyms
        nls_filter_ws = tmp_root / "nls_filter_ws"
        flt_src = nls_filter_ws / "Fw.edu" / "Mod.m" / "src"
        flt_src.mkdir(parents=True, exist_ok=True)
        (flt_src / "FltDlg.cpp").write_text(
            '#include "CATDlgDialog.h"\n'
            'SetTitle("+");\n'
            'SetTitle("-");\n'
            'SetTitle("v3.9.2");\n'
            'SetTitle("V1.0-beta1");\n'
            'SetTitle("123");\n'
            'SetTitle("...");\n'
            'SetTitle("   ");\n'
            'SetTitle("BOM");\n'
            'SetTitle("View");\n'
            'SetTitle("Version 3");\n'
            'SetTitle("vMode");\n'
            'SetTitle("确定");\n',
            encoding="utf-8",
        )
        # 7.11 check_nls_conventions ignores 0-byte / whitespace / BOM-only .CATNls in missing_zh
        flt_msg = nls_filter_ws / "Fw.edu" / "CNext" / "resources" / "msgcatalog"
        flt_msg.mkdir(parents=True, exist_ok=True)
        (flt_msg / "Empty.CATNls").write_bytes(b"")
        (flt_msg / "Spaces.CATNls").write_bytes(b"  \r\n\t\n")
        (flt_msg / "BomOnly.CATNls").write_bytes(b"\xef\xbb\xbf  \n")
        (flt_msg / "NonEmpty.CATNls").write_text('Title = "Hello";\n', encoding="utf-8")

        flt_res = nls_conv.scan_workspace(nls_filter_ws)
        flt_titles = [x["literal"] for x in flt_res["hardcoded_settitle"]]
        flt_missing = [Path(x["file"]).name for x in flt_res["missing_zh"]]
        ck(
            "check_nls_conventions ignores symbols/versions and keeps acronyms/labels",
            flt_titles == ["BOM", "View", "Version 3", "vMode", "确定"],
            str(flt_titles),
        )
        ck(
            "check_nls_conventions ignores empty/BOM-only .CATNls in missing_zh",
            flt_missing == ["NonEmpty.CATNls"],
            str(flt_missing),
        )

        # 8. ChangeSet preserves original EOL (LF vs CRLF) & GBK+LF
        eol_ws = tmp_root / "eol_ws"
        eol_ws.mkdir(parents=True, exist_ok=True)
        lf_cpp = eol_ws / "LfSample.cpp"
        lf_cpp.write_bytes(b"int a = 1;\nint b = 2;\n")
        crlf_cpp = eol_ws / "CrlfSample.cpp"
        crlf_cpp.write_bytes(b"int a = 1;\r\nint b = 2;\r\n")
        gbk_dir = eol_ws / "Simplified_Chinese"
        gbk_dir.mkdir(parents=True, exist_ok=True)
        gbk_lf = gbk_dir / "Msg.CATNls"
        gbk_lf.write_bytes(("Title = 你好;\n").encode("gbk"))
        new_cpp = eol_ws / "NewFile.cpp"
        cs_eol = ChangeSet(action="eol_preserve", description="preserve eol")
        cs_eol.add_modify(lf_cpp, "int a = 1;\nint b = 3;\n")
        cs_eol.add_modify(crlf_cpp, "int a = 1;\nint b = 3;\n")
        cs_eol.add_modify(gbk_lf, "Title = 世界;\n")
        cs_eol.add_create(new_cpp, "int x = 0;\n")
        res_eol = cs_eol.apply(workspace_root=eol_ws)
        ck("ChangeSet.apply EOL succeeds", res_eol.get("execution", {}).get("status") == "success", str(res_eol))
        ck("ChangeSet.apply mixed EOL postconditions pass", res_eol.get("verification", {}).get("status") == "passed", str(res_eol.get("verification")))
        ck("ChangeSet modify preserves LF", lf_cpp.read_bytes() == b"int a = 1;\nint b = 3;\n")
        ck("ChangeSet modify preserves CRLF", crlf_cpp.read_bytes() == b"int a = 1;\r\nint b = 3;\r\n")
        ck("ChangeSet modify preserves GBK+LF", gbk_lf.read_bytes() == ("Title = 世界;\n").encode("gbk"))
        ck("ChangeSet create defaults to CRLF", new_cpp.read_bytes() == b"int x = 0;\r\n")
        cs_patch = ChangeSet(action="eol_patch", description="patch eol")
        cs_patch.add_patch(Patch(file=lf_cpp, operation="insert_after", target="int a = 1;", content="int mid = 9;"))
        res_patch = cs_patch.apply(workspace_root=eol_ws)
        ck("ChangeSet patch succeeds", res_patch.get("execution", {}).get("status") == "success", str(res_patch))
        ck("ChangeSet patch preserves LF", b"\r\n" not in lf_cpp.read_bytes() and b"int mid = 9;\n" in lf_cpp.read_bytes())
        # 9. build._compute_warning_diff
        import build as _build_mod
        wd_ws = tmp_root / "warn_diff_ws"
        wd_ws.mkdir(parents=True, exist_ok=True)
        w1 = {"file": "a.cpp", "line": 10, "code": "C4100", "message": "unused"}
        w2 = {"file": "b.cpp", "line": 20, "code": "C4244", "message": "conv"}
        d1 = _build_mod._compute_warning_diff(wd_ws, "ModA.m", [w1], update_baseline=True)
        ck("warning_diff first run no baseline", d1["has_baseline"] is False and d1["new_count"] == 1, str(d1))
        w1m = {"file": "a.cpp", "line": 99, "code": "C4100", "message": "unused"}
        d2 = _build_mod._compute_warning_diff(wd_ws, "ModA.m", [w1m, w2], update_baseline=False)
        ck("warning_diff ignores line shift and detects new", d2["has_baseline"] is True and d2["baseline_count"] == 1 and d2["new_count"] == 1, str(d2))
        d3 = _build_mod._compute_warning_diff(wd_ws, "ModA.m", [], update_baseline=True)
        ck("warning_diff detects resolved", d3["has_baseline"] is True and d3["resolved_count"] == 1 and d3["new_count"] == 0, str(d3))
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)

    print("\n" + "=" * 70)
    print(f"  Result: {passed}/{total} passed")
    print("=" * 70)
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
