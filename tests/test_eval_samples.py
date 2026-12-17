"""固定评测样本集(T1)的离线守卫测试。

只验证「清单与脚本的骨架没坏」:
- manifest 里每个样本文件存在、sha256 与清单一致;
- v0.7.x 要求的质量维度都有样本覆盖;
- 合成样本页数/图片数与说明一致;
- Markdown 计数口径用小样例校验(不跑转换、不碰云端);
- 无凭证时云端后端被判 skipped(不发起请求);
- 哈希不符默认跳过并标 spec_mismatch。

完整评测运行见 scripts/eval_samples.py;这里不跑真实转换,保持离线全绿。
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "samples" / "eval" / "manifest.json"
SCRIPT = ROOT / "scripts" / "eval_samples.py"

#: T1 验收要求覆盖的维度
REQUIRED_CATEGORIES = {
    "multi_column", "cross_page_image", "complex_table",
    "formula", "sub_superscript", "special_chars", "footnote",
}


def _load_eval_module():
    spec = importlib.util.spec_from_file_location("eval_samples", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["eval_samples"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def ev():
    return _load_eval_module()


@pytest.fixture(scope="module")
def manifest():
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def test_manifest_schema_and_hashes(manifest):
    assert manifest["schema"] == 1
    items = manifest["samples"]
    assert len(items) >= 8, "样本清单过短"
    ids = [i["id"] for i in items]
    assert len(ids) == len(set(ids)), "样本 id 重复"
    for item in items:
        path = ROOT / item["file"]
        assert path.exists(), f"样本缺失: {item['file']}"
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert digest == item["sha256"], (
            f"样本哈希与清单不符: {item['id']} — 改过样本请用 "
            "`uv run python scripts/eval_samples.py --update-manifest`"
        )
        assert item["bytes"] == path.stat().st_size
        assert item["expect"] in ("success", "failure")


def test_required_quality_dimensions_covered(manifest):
    covered = {c for item in manifest["samples"] for c in item["categories"]}
    missing = REQUIRED_CATEGORIES - covered
    assert not missing, f"缺少评测维度: {sorted(missing)}"
    # 必须有一个明确的负向对照样本
    assert any(item["expect"] == "failure" for item in manifest["samples"])
    # 扫描/混合样本必须标 needs_cloud,否则会被本地后端当成有语义的结果
    for item in manifest["samples"]:
        if item["type"] in ("scanned", "hybrid"):
            assert item["needs_cloud"] is True, item["id"]


def test_synthetic_samples_shape(manifest):
    """合成样本的页数与图片数符合设计(跨页图两页各有 1 张图)。"""
    import pymupdf

    by_id = {i["id"]: i for i in manifest["samples"]}
    expected = {
        "cross-page-image": (2, [1, 1]),
        "complex-table": (2, [0, 0]),
        "special-chars": (1, [0]),
    }
    for sid, (pages, imgs) in expected.items():
        path = ROOT / by_id[sid]["file"]
        with pymupdf.open(path) as doc:
            assert doc.page_count == pages, sid
            assert [len(p.get_images()) for p in doc] == imgs, sid


def test_markdown_metrics_counts(ev):
    md = (
        "# 标题\n\n"
        "正文段落，含图片 ![图](images/a.png) 与公式 $a+b$ 与 $$x^2$$。\n\n"
        "| 列 | 值 |\n| --- | --- |\n| a | 1 |\n\n"
        "[^1]: 脚注内容\n\n"
        "<!-- page 1 -->\n\n"
        "```\n![not counted](images/b.png)\n$$\n```\n"
    )
    m = ev._markdown_metrics(md)
    assert m["md_headings"] == 1
    assert m["md_images"] == 1          # 围栏代码块里的图不计
    assert m["md_tables"] == 1
    assert m["md_math_display"] == 1
    assert m["md_math_inline"] == 1
    assert m["md_footnotes"] == 1
    assert m["md_page_marks"] == 1
    assert m["md_code_blocks"] == 1
    assert m["md_chars"] > 0


def test_missing_credentials_does_not_leak_or_request(ev, monkeypatch, tmp_path):
    monkeypatch.setattr(ev, "ROOT", tmp_path)   # 没有 apikey.json
    monkeypatch.delenv("MINERU_API_TOKEN", raising=False)
    monkeypatch.delenv("PADDLEOCR_TOKEN", raising=False)
    assert ev.missing_credentials("pymupdf") is None
    for backend in ("mineru", "paddleocr", "auto"):
        reason = ev.missing_credentials(backend)
        assert reason and "凭证" in reason
    monkeypatch.setenv("MINERU_API_TOKEN", "dummy-not-a-real-token")
    assert ev.missing_credentials("mineru") is None


def test_cloud_sample_skipped_without_credentials(ev, manifest, monkeypatch):
    monkeypatch.setattr(ev, "_apikey_services", lambda: set())
    monkeypatch.delenv("MINERU_API_TOKEN", raising=False)
    monkeypatch.delenv("PADDLEOCR_TOKEN", raising=False)
    item = next(i for i in manifest["samples"] if i["id"] == "scanned-book")
    row = ev._evaluate_sample(item, "mineru", timeout=5,
                              allow_hash_mismatch=False, prev_human={})
    assert row["status"] == "skipped"
    assert "凭证" in row["skip_reason"]
    assert row["matches_expect"] is None   # 未跑就不判对错


def test_carry_human_skips_no_ui_unreviewed(ev, tmp_path):
    """`unreviewed（无界面环境）` 也是未抽检,不能被 --carry-human 当成已审核。"""
    prev = tmp_path / "prev.json"
    prev.write_text(json.dumps({"results": [
        {"sample_id": "text-book", "backend": "pymupdf",
         "human": {"verdict": "unreviewed（无界面环境）", "notes": "无界面"}},
        {"sample_id": "formula", "backend": "pymupdf",
         "human": {"verdict": "issues", "notes": "公式未渲染"}},
    ]}, ensure_ascii=False), encoding="utf-8")
    carried = ev._carry_human(prev)
    assert ("text-book", "pymupdf") not in carried
    assert carried[("formula", "pymupdf")]["verdict"] == "issues"


def test_hash_mismatch_skips_by_default(ev, manifest):
    item = dict(next(i for i in manifest["samples"] if i["id"] == "text-book"))
    item["sha256"] = "0" * 64
    row = ev._evaluate_sample(item, "pymupdf", timeout=5,
                              allow_hash_mismatch=False, prev_human={})
    assert row["status"] == "skipped"
    assert row["skip_reason"].startswith("spec_mismatch")
    assert row["hash_match"] is False
    assert row["metrics"] is None
