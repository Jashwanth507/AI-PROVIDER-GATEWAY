// Minimal typings for Google Identity Services (loaded from Google's CDN).

interface GoogleCredentialResponse {
  credential: string;
}

interface Window {
  google?: {
    accounts: {
      id: {
        initialize: (options: {
          client_id: string;
          callback: (response: GoogleCredentialResponse) => void;
        }) => void;
        renderButton: (
          parent: HTMLElement | null,
          options: Record<string, unknown>,
        ) => void;
      };
    };
  };
}
