import BookingPage from "@/components/BookingPage";

// Booking status route (Stripe returns here with ?status=success|cancelled).
export default async function Page({ params, searchParams }: PageProps<"/bookings/[id]">) {
  const status = (await searchParams).status;
  return <BookingPage id={(await params).id} result={typeof status === "string" ? status : undefined} />;
}
