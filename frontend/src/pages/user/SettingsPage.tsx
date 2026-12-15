import { zodResolver } from "@hookform/resolvers/zod";
import { KeyRound, Monitor, Moon, Sun, UserRound } from "lucide-react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { mapApiError } from "@/api/errors";
import { useAuth } from "@/auth/auth-context";
import { useChangePassword, useUpdateProfile } from "@/hooks/use-profile";
import { useTheme, type Theme } from "@/theme/theme-context";
import { PageHeader } from "@/components/PageHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

const profileSchema = z.object({
  name: z.string().min(1, "Name is required").max(255),
});

const passwordSchema = z
  .object({
    current_password: z.string().min(1, "Current password is required"),
    new_password: z
      .string()
      .min(10, "At least 10 characters")
      .regex(/[A-Za-z]/, "Must contain a letter")
      .regex(/\d/, "Must contain a digit"),
    confirm_password: z.string().min(1, "Confirm the new password"),
  })
  .refine((values) => values.new_password === values.confirm_password, {
    message: "Passwords do not match",
    path: ["confirm_password"],
  });

type ProfileValues = z.infer<typeof profileSchema>;
type PasswordValues = z.infer<typeof passwordSchema>;

const THEMES: Array<{ value: Theme; label: string; icon: typeof Sun }> = [
  { value: "light", label: "Light", icon: Sun },
  { value: "dark", label: "Dark", icon: Moon },
  { value: "system", label: "System", icon: Monitor },
];

export function SettingsPage() {
  const { user, isAdmin } = useAuth();
  const { theme, setTheme } = useTheme();
  const updateProfile = useUpdateProfile();
  const changePassword = useChangePassword();

  const profileForm = useForm<ProfileValues>({
    resolver: zodResolver(profileSchema),
    defaultValues: { name: user?.fullName ?? "" },
  });
  const passwordForm = useForm<PasswordValues>({
    resolver: zodResolver(passwordSchema),
    defaultValues: { current_password: "", new_password: "", confirm_password: "" },
  });

  const onProfile = profileForm.handleSubmit(async (values) => {
    try {
      await updateProfile.mutateAsync(values.name);
      toast.success("Profile updated");
    } catch (error) {
      const mapped = mapApiError(error);
      toast.error(mapped.title, { description: mapped.message });
    }
  });

  const onPassword = passwordForm.handleSubmit(async (values) => {
    try {
      await changePassword.mutateAsync({
        current_password: values.current_password,
        new_password: values.new_password,
      });
      toast.success("Password changed");
      passwordForm.reset();
    } catch (error) {
      const mapped = mapApiError(error);
      toast.error(mapped.title, { description: mapped.message });
    }
  });

  return (
    <div className="space-y-6">
      <PageHeader
        title="Settings"
        description="Your profile, password and appearance."
        crumbs={[{ label: "Dashboard", to: "/dashboard" }, { label: "Settings" }]}
      />

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <UserRound className="h-4 w-4" aria-hidden /> Profile
            </CardTitle>
            <CardDescription>
              {user?.email} ·{" "}
              <Badge variant={isAdmin ? "default" : "secondary"}>{isAdmin ? "Super admin" : "Developer"}</Badge>{" "}
              · {user?.tenantName}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={onProfile} className="space-y-3" noValidate>
              <div className="space-y-2">
                <Label htmlFor="set-name">Display name</Label>
                <Input id="set-name" {...profileForm.register("name")} />
                {profileForm.formState.errors.name && (
                  <p className="text-xs text-destructive">{profileForm.formState.errors.name.message}</p>
                )}
              </div>
              <Button type="submit" disabled={updateProfile.isPending}>
                {updateProfile.isPending ? "Saving…" : "Save profile"}
              </Button>
            </form>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <KeyRound className="h-4 w-4" aria-hidden /> Change password
            </CardTitle>
            <CardDescription>Existing sessions stay valid until their JWT expires.</CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={onPassword} className="space-y-3" noValidate>
              <div className="space-y-2">
                <Label htmlFor="pw-current">Current password</Label>
                <Input id="pw-current" type="password" autoComplete="current-password" {...passwordForm.register("current_password")} />
                {passwordForm.formState.errors.current_password && (
                  <p className="text-xs text-destructive">{passwordForm.formState.errors.current_password.message}</p>
                )}
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="space-y-2">
                  <Label htmlFor="pw-new">New password</Label>
                  <Input id="pw-new" type="password" autoComplete="new-password" {...passwordForm.register("new_password")} />
                  {passwordForm.formState.errors.new_password && (
                    <p className="text-xs text-destructive">{passwordForm.formState.errors.new_password.message}</p>
                  )}
                </div>
                <div className="space-y-2">
                  <Label htmlFor="pw-confirm">Confirm</Label>
                  <Input id="pw-confirm" type="password" autoComplete="new-password" {...passwordForm.register("confirm_password")} />
                  {passwordForm.formState.errors.confirm_password && (
                    <p className="text-xs text-destructive">{passwordForm.formState.errors.confirm_password.message}</p>
                  )}
                </div>
              </div>
              <Button type="submit" variant="secondary" disabled={changePassword.isPending}>
                {changePassword.isPending ? "Updating…" : "Change password"}
              </Button>
            </form>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Appearance</CardTitle>
            <CardDescription>Applies to this browser only.</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-2">
            {THEMES.map((option) => (
              <Button
                key={option.value}
                variant={theme === option.value ? "secondary" : "outline"}
                size="sm"
                aria-pressed={theme === option.value}
                onClick={() => setTheme(option.value)}
              >
                <option.icon className="h-4 w-4" /> {option.label}
              </Button>
            ))}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
