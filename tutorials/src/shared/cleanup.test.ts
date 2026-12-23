import assert from "node:assert/strict";
import { test } from "node:test";
import { contestsToDelete } from "./cleanup";

const ME = 2721;
const contest = (id: number, name: string, created_by: number | null, is_editor = true) => ({ id, name, created_by, is_editor });

test("a contest of the exact name that the tutorial account created is deleted", () => {
  const verdict = contestsToDelete([contest(1, "My first contest", ME)], ["My first contest"], ME);
  assert.deepEqual(verdict.delete.map((item) => item.id), [1]);
  assert.deepEqual(verdict.refused, []);
});

test("other contests are left alone, whoever made them and whatever they are called", () => {
  const listed = [
    contest(1, "My first contest 2", ME),
    contest(2, "my first contest", ME),
    contest(3, "Starmoen Open", ME),
    contest(4, "Scaling test contest", null, false),
  ];
  const verdict = contestsToDelete(listed, ["My first contest"], ME);
  assert.deepEqual(verdict.delete, []);
  assert.deepEqual(verdict.refused, []);
});

test("a contest of the exact name made by somebody else, or by nobody, is refused and not deleted", () => {
  const verdict = contestsToDelete(
    [contest(1, "My first contest", 99), contest(2, "My first contest", null), contest(3, "My first contest", undefined as unknown as null)],
    ["My first contest"],
    ME,
  );
  assert.deepEqual(verdict.delete, []);
  assert.equal(verdict.refused.length, 3);
});

test("a contest the account made but may no longer change is refused", () => {
  const verdict = contestsToDelete([contest(1, "My first contest", ME, false)], ["My first contest"], ME);
  assert.deepEqual(verdict.delete, []);
  assert.equal(verdict.refused.length, 1);
});

test("no names, nothing deleted", () => {
  assert.deepEqual(contestsToDelete([contest(1, "My first contest", ME)], [], ME).delete, []);
});
