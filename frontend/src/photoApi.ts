import axios, { type AxiosError } from "axios";

export function apiErrorMessage(error: unknown, fallback: string): string {
  const response = (error as AxiosError<{ detail?: string }>)?.response;
  if (response?.status !== 429) return fallback;
  if (response.data?.detail === "Too many failed API key attempts") {
    return "Too many failed API key attempts. Wait one minute before trying again, even with the correct key.";
  }
  return "Too many requests. Try again in one minute.";
}

export async function deletePhoto(id: string): Promise<void> {
  try {
    await axios.delete(`/api/photos/${id}`);
  } catch (error) {
    if ((error as AxiosError)?.response?.status !== 404) throw error;
  }
}
