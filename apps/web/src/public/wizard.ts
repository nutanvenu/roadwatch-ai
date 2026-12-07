import type { LocationMethod } from "../api/types";

export interface WizardState {
  immediateDanger: boolean | null;
  categoryKey: string;
  helpMeClassify: boolean;
  description: string;
  incidentTime: string;
  locationMethod: LocationMethod | null;
  latitude: number | null;
  longitude: number | null;
  accuracy: number | null;
  addressText: string;
  files: File[];
  reporterMode: "anonymous" | "contact";
  contactType: "email" | "phone";
  contactValue: string;
  contactConsent: boolean;
  acknowledged: boolean;
}

export const initialWizardState: WizardState = {
  immediateDanger: null,
  categoryKey: "",
  helpMeClassify: false,
  description: "",
  incidentTime: "",
  locationMethod: null,
  latitude: null,
  longitude: null,
  accuracy: null,
  addressText: "",
  files: [],
  reporterMode: "anonymous",
  contactType: "email",
  contactValue: "",
  contactConsent: false,
  acknowledged: false,
};

export const STEPS = ["Start", "Issue details", "Location", "Photos", "Your identity", "Review & submit"] as const;

export type Errors = Record<string, string>;

export function validateStep(step: number, s: WizardState, now = new Date()): Errors {
  const errors: Errors = {};
  if (step === 0) {
    if (s.immediateDanger === null) errors.immediateDanger = "Choose whether anyone is in immediate danger.";
    if (s.immediateDanger === true) errors.immediateDanger = "Call 911 now. This service cannot dispatch help.";
  }
  if (step === 1) {
    if (!s.categoryKey && !s.helpMeClassify) errors.category = "Choose a category or select “Help me choose”.";
    const length = s.description.trim().length;
    if (length < 15) errors.description = "Describe the concern in at least 15 characters.";
    if (length > 2000) errors.description = "Keep the description under 2000 characters.";
    if (s.incidentTime && new Date(s.incidentTime).getTime() > now.getTime() + 5 * 60_000) {
      errors.incidentTime = "The time cannot be in the future.";
    }
  }
  if (step === 2) {
    if (!s.locationMethod) errors.location = "Choose a location option, or select “I don’t know the location”.";
    if ((s.locationMethod === "map_pin" || s.locationMethod === "device") && (s.latitude === null || s.longitude === null)) {
      errors.location = "Place a pin on the map, enter coordinates, or choose another option.";
    }
    if (s.locationMethod === "address_text" && !s.addressText.trim()) {
      errors.addressText = "Enter a nearby address or intersection.";
    }
  }
  if (step === 4 && s.reporterMode === "contact") {
    const value = s.contactValue.trim();
    if (!value) errors.contactValue = "Enter contact details or choose to submit without identity.";
    else if (s.contactType === "email" && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(value)) {
      errors.contactValue = "Enter a valid email address.";
    } else if (s.contactType === "phone" && !/^\+?[\d\s().-]{7,20}$/.test(value)) {
      errors.contactValue = "Enter a valid phone number.";
    }
    if (!s.contactConsent) errors.contactConsent = "Consent is needed before we store contact details.";
  }
  if (step === 5 && !s.acknowledged) {
    errors.acknowledged = "Please confirm you have read the privacy notice.";
  }
  return errors;
}

export function validateFiles(
  files: File[],
  existing: number,
  limits: { maxFiles: number; maxBytes: number; types: string[] },
): string | null {
  if (existing + files.length > limits.maxFiles) return `You can add up to ${limits.maxFiles} photos.`;
  for (const file of files) {
    if (!limits.types.includes(file.type)) return `${file.name}: only JPEG or PNG photos are accepted.`;
    if (file.size > limits.maxBytes) return `${file.name} is larger than ${Math.round(limits.maxBytes / 1048576)} MB.`;
    if (file.size === 0) return `${file.name} is empty.`;
  }
  return null;
}

export function buildPayload(s: WizardState, noticeVersion: string): Record<string, unknown> {
  const method = s.locationMethod ?? "unknown";
  const location: Record<string, unknown> = { method };
  if (method === "map_pin" || method === "device") {
    location.latitude = s.latitude;
    location.longitude = s.longitude;
    if (s.accuracy !== null) location.accuracy_meters = Math.min(s.accuracy, 100000);
  }
  if (method === "address_text") location.address_text = s.addressText.trim();
  const reporter =
    s.reporterMode === "contact"
      ? {
          mode: "contact",
          contact_type: s.contactType,
          contact_value: s.contactValue.trim(),
          contact_consent: s.contactConsent,
        }
      : { mode: "anonymous" };
  return {
    category_key: s.helpMeClassify ? null : s.categoryKey || null,
    help_me_classify: s.helpMeClassify,
    description: s.description.trim(),
    incident_time: s.incidentTime ? new Date(s.incidentTime).toISOString() : null,
    location,
    reporter,
    privacy_notice_version: noticeVersion,
    acknowledged: s.acknowledged,
    immediate_danger: false,
  };
}
