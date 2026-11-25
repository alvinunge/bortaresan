// Trip search filters, shared by the server trips page and the client search form.
export const FILTERS = ["opponent", "departure_airport", "date_from", "date_to", "max_price"] as const;
export type Filters = Partial<Record<(typeof FILTERS)[number], string>>;
