import { describe, expect, it } from "vitest";
import { parseSseBlocks } from "@/api/aiChat";

describe("parseSseBlocks (P2-11)", () => {
  it("parses complete event blocks and keeps a partial trailing buffer", () => {
    const { events, rest } = parseSseBlocks(
      'event: token\ndata: {"text":"Hi"}\n\nevent: done\ndata: {"ok":true}\n\nevent: meta\ndata: {"sta',
    );
    expect(events).toEqual([
      { event: "token", data: '{"text":"Hi"}' },
      { event: "done", data: '{"ok":true}' },
    ]);
    expect(rest).toBe('event: meta\ndata: {"sta');
  });

  it("joins multi-line data fields", () => {
    const { events } = parseSseBlocks("event: token\ndata: {\"a\":1,\ndata: \"b\":2}\n\n");
    expect(events).toHaveLength(1);
    const first = events[0];
    expect(first).toBeDefined();
    expect(first?.data).toBe('{"a":1,\n"b":2}');
  });
});
