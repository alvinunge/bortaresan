import AuthForm from "@/components/AuthForm";

// signup route; passes the ?next= redirect target.
export default async function Page({ searchParams }: PageProps<"/signup">) {
  const next = (await searchParams).next;
  return <AuthForm mode="signup" next={typeof next === "string" ? next : undefined} />;
}
