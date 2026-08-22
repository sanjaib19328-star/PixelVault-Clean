import { API_BASE_URL } from '../config/api';

export function getCleanFileDownloadUrl(cleanedFileUrl: string): string {
  if (cleanedFileUrl.startsWith('http://') || cleanedFileUrl.startsWith('https://')) {
    return cleanedFileUrl;
  }
  const baseUrl = API_BASE_URL.replace(/\/+$/, '');
  const path = cleanedFileUrl.startsWith('/') ? cleanedFileUrl : `/${cleanedFileUrl}`;
  return `${baseUrl}${path}`;
}

export function downloadBlob(blob: Blob, filename: string): void {
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  window.URL.revokeObjectURL(url);
  document.body.removeChild(a);
}

export function downloadJson(data: object, filename: string): void {
  const jsonStr = JSON.stringify(data, null, 2);
  const blob = new Blob([jsonStr], { type: 'application/json' });
  downloadBlob(blob, filename);
}
