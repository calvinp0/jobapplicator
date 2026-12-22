import { API_BASE, apiRequest, apiUpload } from "./client";
import type { Job } from "./types";

export interface KitFile {
  key: string;
  name: string;
  label: string;
}

export interface SentResume {
  name: string;
  source: string;
  size: number;
  created_at: string;
}

export interface FormQuestion {
  id: string;
  question: string;
  answer: string;
  /** answered, sensitive, unknown, suspicious, or edited (by you). */
  status: string;
  reason: string;
}

export interface WorkBox {
  job_title: string;
  company: string;
  location: string;
  current: boolean;
  from_year: number | null;
  from_month: number | null;
  to_year: number | null;
  to_month: number | null;
  description: string;
}

export interface ApplyKit {
  job: Job;
  platform: string | null;
  resume_files: KitFile[];
  attachments: string[];
  edited_name: string | null;
  sent: SentResume | null;
  personal: Record<string, unknown>;
  links: Record<string, unknown>;
  work_experience: WorkBox[];
  education: Array<Record<string, unknown>>;
  languages: unknown[];
  skills: unknown[];
  questions: FormQuestion[];
  warnings: string[];
}

const at = (jobId: string, path: string) => `/jobs/${jobId}/${path}`;

export const getApplyKit = (jobId: string) => apiRequest<ApplyKit>(at(jobId, "apply-kit"));

/** Plain addresses: a phone saves a file from a link, not from a script. */
export const kitFileUrl = (jobId: string, key: string) =>
  `${API_BASE}${at(jobId, `apply-kit/files/${key}`)}`;
export const attachmentUrl = (jobId: string, name: string) =>
  `${API_BASE}${at(jobId, `apply-kit/attachments/${encodeURIComponent(name)}`)}`;
export const sentResumeUrl = (jobId: string) => `${API_BASE}${at(jobId, "sent-resume/file")}`;

export function uploadEditedResume(jobId: string, file: File) {
  const form = new FormData();
  form.append("file", file);
  return apiUpload<null>(at(jobId, "edited-resume"), form);
}

export const removeEditedResume = (jobId: string) =>
  apiRequest<null>(at(jobId, "edited-resume"), { method: "DELETE" });

export const getSentResume = (jobId: string) =>
  apiRequest<SentResume | null>(at(jobId, "sent-resume"));

export const setSentResume = (jobId: string, file: string) =>
  apiRequest<SentResume>(at(jobId, "sent-resume"), { method: "PUT", body: { file } });

export const removeSentResume = (jobId: string) =>
  apiRequest<null>(at(jobId, "sent-resume"), { method: "DELETE" });

export const markAppliedWith = (jobId: string, sentFile: string | null) =>
  apiRequest<Job>(at(jobId, "mark-applied"), { method: "POST", body: { sent_file: sentFile } });

export const askFormQuestion = (jobId: string, question: string) =>
  apiRequest<FormQuestion>(at(jobId, "questions"), { method: "POST", body: { question } });

export const saveFormAnswer = (jobId: string, id: string, answer: string) =>
  apiRequest<FormQuestion>(at(jobId, `questions/${id}`), { method: "PUT", body: { answer } });

export const deleteFormQuestion = (jobId: string, id: string) =>
  apiRequest<null>(at(jobId, `questions/${id}`), { method: "DELETE" });

export const setFinishOnPc = (jobId: string, on: boolean) =>
  apiRequest<Job>(at(jobId, "finish-on-pc"), { method: "PUT", body: { on } });
