import TripDetail from "@/components/TripDetail";

// Trip details route.
export default async function TripPage({ params }: PageProps<"/trips/[id]">) {
  return <TripDetail id={(await params).id} />;
}
