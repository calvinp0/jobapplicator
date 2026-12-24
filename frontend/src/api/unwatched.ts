import { apiRequest } from "./client";

/** A company whose jobs came from alerts or searches, with no board here. */
export interface UnwatchedCompany {
  company: string;
  jobs: number;
  example: string;
}

export interface FoundBoard {
  provider: "greenhouse" | "lever" | "ashby";
  board_token: string;
  jobs: number;
  in_your_places: number;
  examples: string[];
}

export const listUnwatchedCompanies = (): Promise<UnwatchedCompany[]> =>
  apiRequest("/discovery/unwatched-companies");

export const findBoard = (company: string): Promise<FoundBoard[]> =>
  apiRequest("/discovery/find-board", { method: "POST", body: { company } });
