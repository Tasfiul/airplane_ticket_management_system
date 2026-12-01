export interface Customer {
  customer_id: number;
  first_name: string;
  last_name: string;
  email: string;
  role?: 'USER' | 'ADMIN' | string;
  phone_number?: string;
  passport_number?: string;
  city?: string | null;
  postal_code?: string | null;
  division?: string | null;
  country?: string | null;
  date_of_birth?: string;
  created_at?: string | null;
}

export interface AuthTokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  customer: Customer;
}
