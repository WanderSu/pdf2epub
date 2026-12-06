import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { LibraryScreen } from "./LibraryScreen";
import type { LibraryBook } from "../types";

function makeBook(over: Partial<LibraryBook> = {}): LibraryBook {
  return {
    id: "C:/out/烧纸.epub",
    title: "烧纸",
    author: "[韩] 李沧东",
    size: "1.2 MB",
    bytes: 1_200_000,
    pages: 320,
    date: "2026-11-20",
    type: "TXT",
    backend: "Local",
    epub: "C:/out/烧纸.epub",
    path: "C:/books/烧纸.pdf",
    ...over,
  };
}

const noop = () => {};

function renderLibrary(books: LibraryBook[], onDelete = noop, lang: "zh" | "en" = "zh") {
  return render(
    <LibraryScreen
      lang={lang}
      books={books}
      loading={false}
      outputDir="C:/out"
      onRefresh={noop}
      onOpenFolder={noop}
      onOpenEpub={noop}
      onReconvert={noop}
      onDelete={onDelete}
    />,
  );
}

/** 取 .library-table 上的 grid-cols-[...] 模板(Tailwind 任意值里空格写成下划线) */
function colsOf(el: HTMLElement): string {
  return /grid-cols-\[([^\]]+)\]/.exec(el.className)?.[1] ?? "";
}

describe("LibraryScreen 标题 / 作者分列", () => {
  it("表头把标题与作者拆成两列,同行里作者单独成格", () => {
    const { container } = renderLibrary([makeBook()]);
    // 旧版是一列「标题 / 作者」+ 引导点把两者串在同一行
    expect(screen.queryByText("标题 / 作者")).toBeNull();

    const [head, row] = [...container.querySelectorAll(".library-table")] as HTMLElement[];
    // 七格:书脊 / 标题 / 作者 / 大小 / 页数 / 日期 / 操作
    expect(head.children.length).toBe(7);
    expect(head.children[1].textContent).toBe("标题");
    expect(head.children[2].textContent).toBe("作者");

    expect(row.children.length).toBe(7);
    expect(row.children[1].textContent).toContain("烧纸");
    expect(row.children[1].textContent).not.toContain("李沧东");
    expect(row.children[2].textContent).toBe("[韩] 李沧东");
  });
});

describe("LibraryScreen 列宽", () => {
  it("表头与数据行共用同一套列宽(否则列会串)", () => {
    const { container } = renderLibrary([makeBook()]);
    const [head, row] = [...container.querySelectorAll(".library-table")] as HTMLElement[];
    expect(colsOf(head)).not.toBe("");
    expect(colsOf(head)).toBe(colsOf(row));
  });

  it("操作列按语言预留宽度:英文文案更长,要给到 320px", () => {
    const zh = renderLibrary([makeBook()]);
    const [zhHead] = [...zh.container.querySelectorAll(".library-table")] as HTMLElement[];
    // 中文:书脊 / 标题 / 作者 / 大小 / 页数 / 日期 / 操作
    expect(colsOf(zhHead).split("_").pop()).toBe("272px");
    zh.unmount();

    const en = renderLibrary([makeBook()], noop, "en");
    const [enHead, enRow] = [...en.container.querySelectorAll(".library-table")] as HTMLElement[];
    expect(colsOf(enHead).split("_").pop()).toBe("320px");
    expect(colsOf(enRow)).toBe(colsOf(enHead));
  });

  it("英文操作按钮不折行,整组靠右", () => {
    renderLibrary([makeBook()], noop, "en");
    const open = screen.getByText("OPEN EPUB");
    const cluster = open.parentElement as HTMLElement;
    // 折行会把「OPEN EPUB」拆成两行 / 挤出右边界,这正是原来的问题
    expect(cluster.className).toContain("whitespace-nowrap");
    expect(cluster.className).toContain("justify-end");
    expect(screen.getByText("AI OPTIMIZE")).toBeTruthy();
    expect(screen.getByText("RE-CONVERT")).toBeTruthy();
  });
});

describe("LibraryScreen 删除书目", () => {
  it("每行都有删除入口,确认框点名书名、EPUB 路径与删除范围", () => {
    renderLibrary([makeBook()]);
    fireEvent.click(screen.getByRole("button", { name: "删除" }));

    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText("烧纸")).toBeTruthy();
    expect(within(dialog).getByText("C:/out/烧纸.epub")).toBeTruthy();
    // 书目删除 = 记录 + 文件一起删;没有「仅删记录」的选项(会被扫目录加回来)
    expect(within(dialog).getByText("删除记录和 EPUB")).toBeTruthy();
    expect(within(dialog).queryByText("仅移除记录")).toBeNull();
    // 范围写清楚:源文件与 work/ 不动
    expect(within(dialog).getByText(/记录和 EPUB 文件一起删除/)).toBeTruthy();
    expect(within(dialog).getByText(/源文件与 work\//)).toBeTruthy();
  });

  it("确认后回传整本书(记录 + 文件一起删)", () => {
    const onDelete = vi.fn();
    renderLibrary([makeBook()], onDelete);

    fireEvent.click(screen.getByRole("button", { name: "删除" }));
    fireEvent.click(within(screen.getByRole("dialog")).getByText("删除记录和 EPUB"));

    expect(onDelete).toHaveBeenCalledTimes(1);
    expect((onDelete.mock.calls[0][0] as LibraryBook).epub).toBe("C:/out/烧纸.epub");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("多行时删除按钮各自独立(不会串到别的书)", () => {
    const onDelete = vi.fn();
    renderLibrary(
      [makeBook(), makeBook({ id: "C:/out/别的书.epub", title: "别的书", epub: "C:/out/别的书.epub" })],
      onDelete,
    );

    const buttons = screen.getAllByRole("button", { name: "删除" });
    expect(buttons.length).toBe(2);
    fireEvent.click(buttons[1]);
    expect(within(screen.getByRole("dialog")).getByText("别的书")).toBeTruthy();
    fireEvent.click(within(screen.getByRole("dialog")).getByText("删除记录和 EPUB"));
    expect((onDelete.mock.calls[0][0] as LibraryBook).title).toBe("别的书");
  });

  it("没有源文件时不给「重新转换」,但删除入口仍在(记录可能指向已移走的 EPUB)", () => {
    renderLibrary([makeBook({ path: undefined })]);
    expect(screen.queryByText("重新转换")).toBeNull();
    expect(screen.getByRole("button", { name: "删除" })).toBeTruthy();
  });

  it("Esc 关闭确认框且不触发删除", () => {
    const onDelete = vi.fn();
    renderLibrary([makeBook()], onDelete);

    fireEvent.click(screen.getByRole("button", { name: "删除" }));
    fireEvent.keyDown(window, { key: "Escape" });

    expect(screen.queryByRole("dialog")).toBeNull();
    expect(onDelete).not.toHaveBeenCalled();
  });
});
