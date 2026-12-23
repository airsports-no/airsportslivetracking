// Which contests a tutorial's clean-up may delete. Pure, so that it is tested: the rule is the safety of the whole clean-up.
// A contest is deleted only when its name is EXACTLY one the tutorial names AND the logged-in tutorial account created it (and
// can change it). A contest of that name that belongs to anybody else is never touched: the clean-up stops and says so, because
// contest names are unique on the site, so the tutorial could not create its own either.

export type ListedContest = { id: number; name: string; created_by?: number | null; is_editor?: boolean };

export type ContestVerdict = { delete: ListedContest[]; refused: { contest: ListedContest; why: string }[] };

export function contestsToDelete(contests: ListedContest[], names: string[], userId: number): ContestVerdict {
  const wanted = new Set(names);
  const verdict: ContestVerdict = { delete: [], refused: [] };
  for (const contest of contests) {
    if (!wanted.has(contest.name)) continue; // exact, case-sensitive: "My first contest 2" and "my first contest" are other contests
    if (contest.created_by !== userId) {
      verdict.refused.push({ contest, why: "it was not created by the tutorial account" });
    } else if (contest.is_editor !== true) {
      verdict.refused.push({ contest, why: "the tutorial account may not change it" });
    } else {
      verdict.delete.push(contest);
    }
  }
  return verdict;
}
