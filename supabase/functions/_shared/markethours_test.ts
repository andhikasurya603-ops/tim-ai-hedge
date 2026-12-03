import { assertEquals } from "jsr:@std/assert@1";
import { isOpen, wibDate, wibHour } from "./markethours.ts";

Deno.test("isOpen IDX Senin 10:00 WIB true, Sabtu false", () => {
  assertEquals(isOpen("IDX", new Date("2026-12-07T03:00:00Z")), true); // Senin 10.00 WIB
  assertEquals(isOpen("IDX", new Date("2026-12-05T03:00:00Z")), false); // Sabtu
  assertEquals(isOpen("IDX", new Date("2026-12-07T09:30:00Z")), false); // Senin 16.30 WIB
  assertEquals(isOpen("IDX", new Date("2026-12-07T01:59:00Z")), false); // 08.59 WIB
});

Deno.test("isOpen US mengikuti DST", () => {
  assertEquals(isOpen("US", new Date("2026-07-15T13:30:00Z")), true); // Rabu 20.30 WIB, 09.30 EDT
  assertEquals(isOpen("US", new Date("2026-12-16T13:30:00Z")), false); // Rabu 20.30 WIB, 08.30 EST
  assertEquals(isOpen("US", new Date("2026-12-16T14:30:00Z")), true); // 09.30 EST
});

Deno.test("crypto selalu buka", () => {
  assertEquals(isOpen("CRYPTO", new Date("2026-12-05T03:00:00Z")), true);
});

Deno.test("tanggal dan jam WIB", () => {
  assertEquals(wibDate(new Date("2026-12-02T23:30:00Z")), "2026-12-03");
  assertEquals(wibHour(new Date("2026-12-03T01:00:00Z")), 8);
});
