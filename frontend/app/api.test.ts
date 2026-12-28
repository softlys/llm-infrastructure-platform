import { expect, test } from "vitest";
import { deltas, describe, number } from "./api";
async function decode(text: string) {
  const bytes = new TextEncoder().encode(text);
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const b of bytes) controller.enqueue(Uint8Array.of(b));
      controller.close();
    },
  });
  const out = [];
  for await (const event of deltas(stream)) out.push(event);
  return out;
}
test("consumes fragments across both line and UTF-8 boundaries", async () => {
  expect(
    await decode(
      ': keepalive\r\ndata: {"choices":[{"delta":{"content":"café"}}]}\n\ndata: {"usage":{"total_tokens":8}}\n\ndata: [DONE]\n\n',
    ),
  ).toEqual([
    { text: "café", tokens: undefined },
    { text: "", tokens: 8 },
  ]);
});
test("treats a truncated stream as failure", async () => {
  await expect(decode("data: {}\n")).rejects.toThrow("closed");
});
test("surfaces provider errors instead of counting a success", async () => {
  await expect(
    decode('data: {"error":{"message":"unavailable"}}\n'),
  ).rejects.toThrow("unavailable");
});
test("renders structured validation without revealing submitted values", () => {
  expect(
    describe({
      detail: [
        { loc: ["body", "password"], msg: "Too short", input: "hidden" },
      ],
    }),
  ).toBe("password Too short");
});
test("preserves fractional rates", () => expect(number(0.125, 2)).toBe("0.13"));
