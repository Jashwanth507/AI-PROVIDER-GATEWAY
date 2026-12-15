import { AlertCircle, RefreshCw, Search, Users } from "lucide-react";
import { useState } from "react";

import { useAdminUsers } from "@/hooks/admin-management";
import { DateCell } from "@/components/DateCell";
import { PageHeader } from "@/components/PageHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";

const PAGE_SIZE = 25;

export function AdminUsersPage() {
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const users = useAdminUsers(search, PAGE_SIZE, offset);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Users"
        description="Every dashboard account across tenants."
        crumbs={[{ label: "Admin", to: "/admin" }, { label: "Users" }]}
      />

      <Card>
        <CardContent className="space-y-4 p-4">
          <div className="relative max-w-sm">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" aria-hidden />
            <Input
              className="pl-8"
              placeholder="Search email, name or tenant"
              aria-label="Search users"
              value={search}
              onChange={(event) => {
                setSearch(event.target.value);
                setOffset(0);
              }}
            />
          </div>

          {users.isPending ? (
            <div className="space-y-2">
              <Skeleton className="h-8 w-full" />
              <Skeleton className="h-8 w-full" />
              <Skeleton className="h-8 w-2/3" />
            </div>
          ) : users.isError ? (
            <div className="flex flex-col items-start gap-2 text-sm text-destructive">
              <span className="flex items-center gap-2">
                <AlertCircle className="h-4 w-4" aria-hidden /> Could not load users.
              </span>
              <Button variant="outline" size="sm" onClick={() => users.refetch()}>
                <RefreshCw className="h-3 w-3" /> Retry
              </Button>
            </div>
          ) : (users.data?.length ?? 0) === 0 ? (
            <div className="flex flex-col items-center gap-2 p-8 text-center">
              <Users className="h-8 w-8 text-muted-foreground" aria-hidden />
              <p className="font-medium">No users found</p>
              <p className="text-sm text-muted-foreground">
                {search ? "Try a different search." : "Users appear here after they register."}
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                    <th className="py-2 pr-4 font-medium">User</th>
                    <th className="py-2 pr-4 font-medium">Role</th>
                    <th className="py-2 pr-4 font-medium">Status</th>
                    <th className="hidden py-2 pr-4 font-medium md:table-cell">Tenant</th>
                    <th className="hidden py-2 font-medium sm:table-cell">Created</th>
                  </tr>
                </thead>
                <tbody>
                  {users.data?.map((user) => (
                    <tr key={user.id} className="border-b last:border-0">
                      <td className="py-2 pr-4">
                        <div className="font-medium">{user.full_name ?? "—"}</div>
                        <div className="text-xs text-muted-foreground">{user.email}</div>
                      </td>
                      <td className="py-2 pr-4">
                        <Badge variant={user.role === "super_admin" ? "default" : "secondary"}>
                          {user.role.replace("_", " ")}
                        </Badge>
                      </td>
                      <td className="py-2 pr-4">
                        <Badge variant={user.status === "active" ? "success" : "outline"}>{user.status}</Badge>
                      </td>
                      <td className="hidden py-2 pr-4 md:table-cell">{user.tenant_name}</td>
                      <td className="hidden py-2 text-xs text-muted-foreground sm:table-cell">
                        <DateCell iso={user.created_at} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>Offset {offset}</span>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>
                Previous
              </Button>
              <Button variant="outline" size="sm" disabled={(users.data?.length ?? 0) < PAGE_SIZE} onClick={() => setOffset(offset + PAGE_SIZE)}>
                Next
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
