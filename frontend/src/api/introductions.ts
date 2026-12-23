import { apiRequest } from "./client";

export type IntroductionStatus = "to_ask" | "asked" | "introduced" | "no";

/** One of your own connections who works at a job's company. */
export interface CompanyContact {
  id: string;
  name: string;
  linkedin_url: string | null;
  company: string;
  position: string;
  field: "technical" | "recruiting" | "other";
  /** "maybe" when only the start of the company's name is the same. */
  match: "yes" | "maybe";
}

export interface Introduction {
  id: string;
  job_id: string | null;
  job_title: string | null;
  job_url: string | null;
  company: string;
  /** Your connection: the person you write to. */
  connector_name: string;
  /** Your connection works at the company themselves. */
  direct: boolean;
  /** Whom they could introduce you to; empty when asking who they know. */
  employee_name: string;
  employee_position: string;
  status: IntroductionStatus;
  status_at: string;
  note: string;
}

export interface NewIntroduction {
  job_id?: string;
  company?: string;
  connector_name: string;
  direct?: boolean;
  employee_name?: string;
  employee_position?: string;
}

export interface JobIntroductionsView {
  /** How many connections are imported in all. */
  connections: number;
  contacts: CompanyContact[];
  introductions: Introduction[];
}

export interface ContactsState {
  total: number;
  imported_at: string | null;
}

export const getContacts = (): Promise<ContactsState> => apiRequest("/contacts");

/** Replaces your connections with those in LinkedIn's Connections.csv. */
export const importContacts = (csv: string): Promise<ContactsState> =>
  apiRequest("/contacts", { method: "PUT", body: { csv } });

export const deleteContacts = (): Promise<void> => apiRequest("/contacts", { method: "DELETE" });

export const getJobIntroductions = (jobId: string): Promise<JobIntroductionsView> =>
  apiRequest(`/jobs/${jobId}/introductions`);

export const listIntroductions = (): Promise<Introduction[]> => apiRequest("/introductions");

export const createIntroduction = (body: NewIntroduction): Promise<Introduction> =>
  apiRequest("/introductions", { method: "POST", body });

export const updateIntroduction = (
  id: string,
  body: { status?: IntroductionStatus; note?: string },
): Promise<Introduction> => apiRequest(`/introductions/${id}`, { method: "PATCH", body });

export const deleteIntroduction = (id: string): Promise<void> =>
  apiRequest(`/introductions/${id}`, { method: "DELETE" });
