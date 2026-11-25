import AuthForm from "@/components/AuthForm";

// login route; passes the ?next= redirect target.
export default async function Page({ searchParams }: PageProps<"/login">) {
  const next = (await searchParams).next;
  return <AuthForm mode="login" next={typeof next === "string" ? next : undefined} />;
}
