// Shared TypeScript types for backend API responses.
// These mirror the Pydantic response models in backend/schemas.py — keep them
// in sync when either side changes.

export interface UserBrief {
  id: number;
  full_name?: string | null;
  profile_image?: string | null;
}

export interface WorkerBrief {
  id: number;
  full_name?: string | null;
  skill?: string | null;
  hourly_rate?: number | null;
  rating?: number | null;
  profile_image?: string | null;
}

/** Mirrors PriceFairnessResponse (backend/schemas.py). */
export type PriceFairnessLabel =
  | 'below_average'
  | 'near_average'
  | 'above_average'
  | 'insufficient_data';

export interface PriceFairnessInfo {
  worker_price?: number | null;
  area_average_price?: number | null;
  price_difference_percent?: number | null;
  price_fairness: PriceFairnessLabel;
  comparable_count: number;
  price_unit?: 'service' | 'hourly' | null;
}

/** Mirrors WorkerResponse (backend/schemas.py). */
export interface WorkerResponse extends WorkerBrief {
  phone?: string | null;
  email?: string | null;
  age?: number | null;
  alternate_phone?: string | null;
  experience_years?: number | null;
  bio?: string | null;
  /** Free-text working hours, e.g. "Mon-Sat 9am-6pm". */
  timings?: string | null;
  availability?: boolean | null;
  current_status?: string | null;
  city?: string | null;
  pincode?: string | null;
  location?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  total_jobs?: number | null;
  completed_jobs?: number | null;
  aadhaar_verified?: boolean | null;
  verified?: boolean;
  distance_km?: number | null;
  service_price?: number | null;
  review_count?: number | null;
  match_score?: number | null;
  is_new_worker?: boolean | null;
  is_exploration_slot?: boolean | null;
  price_fairness?: PriceFairnessInfo | null;
  created_at?: string | null;
  // Not returned by the backend — screens read these defensively as legacy
  // aliases and must not rely on them being present.
  alt_phone?: string | null;
  address?: string | null;
}

/** Mirrors BookingResponse (backend/schemas.py). Dates/times arrive as ISO strings. */
export interface BookingResponse {
  id: number;
  user_id: number;
  worker_id?: number | null;
  service_id?: number | null;
  booking_date?: string | null;
  booking_time?: string | null;
  status?: string | null;
  problem_description?: string | null;
  estimated_price?: number | null;
  final_price?: number | null;
  original_agreed_price?: number | null;
  proposed_final_price?: number | null;
  price_approval_required?: boolean;
  /**
   * Whose number is currently on the table while the booking is in price
   * negotiation: 'user' (the client's budget/counter) or 'worker' (the
   * worker's quote). final_price != null means the price is agreed & locked.
   * Null on legacy rows — treat as 'worker' (historically only workers quoted).
   */
  price_proposed_by?: 'user' | 'worker' | null;
  customer_address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  started_at?: string | null;
  ended_at?: string | null;
  created_at?: string | null;
  user?: UserBrief | null;
  worker?: WorkerBrief | null;
}

export type BookingOTPPhase = 'start' | 'completion';

/** Worker-facing response from POST /bookings/{id}/otp/request (never includes OTP or hash). */
export interface BookingOTPRequestResponse {
  booking_id: number;
  phase: BookingOTPPhase;
  expires_at: string;
  max_attempts: number;
  status: 'active';
  message: string;
}

/** Customer-facing response from GET /bookings/{id}/otp (active OTP only). */
export interface BookingOTPCustomerResponse {
  booking_id: number;
  phase: BookingOTPPhase;
  otp: string;
  expires_at: string;
  attempts: number;
  max_attempts: number;
  attempts_remaining: number;
}

/** Mirrors RatingReviewResponse. */
export interface ReviewResponse {
  id: number;
  booking_id?: number | null;
  user_id?: number | null;
  /** Display name (pseudonym) of whoever WROTE the review — the client for
   * client-written reviews, the worker for worker-written ones. Present on
   * GET /reviews/ responses. */
  user_name?: string | null;
  worker_id?: number | null;
  /** 'user' = client reviewed the worker (default/legacy),
   * 'worker' = worker reviewed the client. */
  reviewer_role?: 'user' | 'worker' | null;
  rating: number;
  review_text?: string | null;
  /** Optional photo URL attached by the reviewer (single-image legacy field;
   * kept in sync with the first entry of review_images). */
  review_image?: string | null;
  /** Up to 5 image URLs attached to this review. */
  review_images?: string[] | null;
  created_at?: string | null;
}

/** Mirrors the dict returned by GET /job-history/. */
export interface JobHistoryResponse {
  id: number;
  booking_id?: number | null;
  worker_id?: number | null;
  user_id?: number | null;
  completion_notes?: string | null;
  completed_at?: string | null;
}

/** Mirrors PaymentResponse (backend/schemas.py). */
export interface PaymentResponse {
  id: number;
  booking_id?: number | null;
  user_id?: number | null;
  worker_id?: number | null;
  amount: number;
  payment_method?: string | null;
  /** 'created' (checkout open), 'paid' (verified), 'failed', legacy 'pending'. */
  payment_status?: string | null;
  transaction_id?: string | null;
  razorpay_order_id?: string | null;
  razorpay_payment_id?: string | null;
  paid_at?: string | null;
  created_at?: string | null;
}

/** Mirrors PaymentOrderResponse — everything needed to open Razorpay Checkout. */
export interface PaymentOrderResponse {
  payment_id: number;
  order_id: string;
  key_id: string;
  amount_paise: number;
  amount: number;
  currency: string;
}

/** Razorpay Checkout success payload posted back from the WebView. */
export interface RazorpaySuccessPayload {
  razorpay_order_id: string;
  razorpay_payment_id: string;
  razorpay_signature: string;
}

/** Mirrors WorkReportResponse — the worker's proof-of-work for a booking. */
export interface WorkReportResponse {
  id: number;
  booking_id: number;
  worker_id: number;
  user_id: number;
  note?: string | null;
  images: string[];
  created_at?: string | null;
}


/** Mirrors ChatMessageResponse. */
export interface ChatMessageResponse {
  id: number;
  sender_id?: number | null;
  receiver_id?: number | null;
  booking_id?: number | null;
  message?: string | null;
  sent_at?: string | null;
}

/** Mirrors UserResponse. */
export interface UserProfileResponse {
  id: number;
  full_name?: string | null;
  phone?: string | null;
  email?: string | null;
  profile_image?: string | null;
  role?: string | null;
  gender?: string | null;
  age?: number | null;
  address?: string | null;
  /** Free-form locality label shown on profiles. */
  location?: string | null;
  alternate_phone?: string | null;
  city?: string | null;
  state?: string | null;
  pincode?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  created_at?: string | null;
  updated_at?: string | null;
  // Not returned by the backend — screens read this defensively as a legacy
  // alias and must not rely on it being present.
  alt_phone?: string | null;
}

/** Completed job as shown on the worker dashboard (derived from bookings + reviews). */
export type PastWorkItem = {
  id: string;
  place: string;
  description: string;
  date: string;
  rating: number;
  review: string;
  /** Photos the client attached to their review (up to 5 URLs). */
  review_images?: string[];
  client_name: string;
  client_avatar?: string;
  payment: number;
  /** Agreed (final) price only — proposals the client never accepted are
   * not earnings, so the dashboard's total badge sums THIS field. */
  earned: number;
  photo?: string;
};
