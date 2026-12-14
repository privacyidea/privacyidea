/**
 * (c) NetKnights GmbH 2026,  https://netknights.it
 *
 * This code is free software; you can redistribute it and/or
 * modify it under the terms of the GNU AFFERO GENERAL PUBLIC LICENSE
 * as published by the Free Software Foundation; either
 * version 3 of the License, or any later version.
 *
 * This code is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
 * GNU AFFERO GENERAL PUBLIC LICENSE for more details.
 *
 * You should have received a copy of the GNU Affero General Public
 * License along with this program.  If not, see <http://www.gnu.org/licenses/>.
 *
 * SPDX-License-Identifier: AGPL-3.0-or-later
 **/
import { HttpClient, HttpErrorResponse } from "@angular/common/http";
import { inject, Injectable } from "@angular/core";
import { PiResponse } from "@app/app.component";
import {
  AuthResponse,
  AuthService,
  AuthServiceInterface,
  MultiChallenge,
  WebAuthnSignRequest
} from "@services/auth/auth.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { EMPTY, from, map, Observable, switchMap, throwError } from "rxjs";
import { catchError } from "rxjs/operators";

import { environment } from "@env/environment";
import { Base64Service, Base64ServiceInterface } from "@services/base64/base64.service";

export interface ValidateCheckDetail {
  attributes?: {
    hideResponseInput?: boolean;
  };
  client_mode?: "poll" | "push";
  message?: string;
  messages?: string[];
  multi_challenge?: {
    attributes?: {
      hideResponseInput?: boolean;
    };
    client_mode?: "poll" | "push";
    message?: string;
    serial?: string;
    transaction_id?: string;
    type?: "push" | "poll";
  }[];
  serial?: string;
  threadid?: number;
  transaction_id?: string;
  transaction_ids?: string[];
  type?: "push" | "poll";
  preferred_client_mode?: "poll" | "push";
  /** The authentication succeeded, and an enroll_via_multichallenge policy started the enrollment of a new token. */
  enroll_via_multichallenge?: boolean;
}

export type ValidateCheckResponse = PiResponse<boolean, ValidateCheckDetail>;

/** The value is the number of challenges that the server created. */
export type TriggerChallengeResponse = PiResponse<number, ValidateCheckDetail>;

/**
 * The state of the challenges of a transaction. "accept": the user confirmed a challenge. "declined": the user declined
 * a challenge that they did not start. "cancelled": the user stopped a challenge that they started. "pending": no
 * challenge is answered, or no valid challenge exists.
 */
export type ChallengeStatus = "accept" | "declined" | "cancelled" | "pending";

export interface PollTransactionDetail {
  challenge_status?: ChallengeStatus;
}

export type PollTransactionResponse = PiResponse<boolean, PollTransactionDetail>;

/**
 * Each WebAuthn token of the user gets its own entry in multi_challenge. The browser can only be asked once, so the
 * allowed credentials of the entries are combined into one sign request; otherwise only the first token could be used.
 * Only entries with the same rpId and challenge can be combined. Each token keeps the rpId it was enrolled with, and
 * the browser rejects the whole request if its rpId does not fit the host of the page, so the first entry whose rpId
 * fits the host decides. If none fits, the first entry decides.
 */
export function mergeWebAuthnSignRequests(
  challenges: MultiChallenge[],
  hostname: string = window.location.hostname
): WebAuthnSignRequest | null {
  const signRequests = challenges
    .filter((challenge) => challenge.type === "webauthn")
    .map((challenge) => challenge.attributes?.webAuthnSignRequest)
    .filter((signRequest) => signRequest !== undefined);
  if (!signRequests.length) {
    return null;
  }
  const fitsHostname = (rpId: string) => hostname === rpId || hostname.endsWith(`.${rpId}`);
  const selectedSignRequest = signRequests.find((signRequest) => fitsHostname(signRequest.rpId)) ?? signRequests[0];
  const allowCredentials = signRequests
    .filter(
      (signRequest) =>
        signRequest.rpId === selectedSignRequest.rpId && signRequest.challenge === selectedSignRequest.challenge
    )
    .flatMap((signRequest) => signRequest.allowCredentials);
  return { ...selectedSignRequest, allowCredentials };
}

/**
 * The browser reports a WebAuthn dialog that the user closed, or that timed out, as NotAllowedError. Its text is in
 * English and tells the user nothing new, so neither the service nor the login page shows an error for it.
 */
export function isBrowserNotAllowedError(error: unknown): boolean {
  return error instanceof DOMException && error.name === "NotAllowedError";
}

export interface PasskeyInitDetail {
  passkey: {
    challenge: string;
    rpId: string;
    transaction_id: string;
    user_verification?: UserVerificationRequirement;
    /** The number of seconds that the server accepts an answer to the challenge. */
    validity_time?: number;
  };
}

export type PasskeyInitResponse = PiResponse<boolean, PasskeyInitDetail>;

export interface PasskeyCheckParams {
  transaction_id: string;
  credential_id: string;
  authenticatorData: string;
  clientDataJSON: string;
  signature: string;
  userHandle: string;
}

export interface ValidateServiceInterface {
  testToken(
    tokenSerial: string,
    otpOrPinToTest: string,
    otponly?: string,
    transactionId?: string
  ): Observable<ValidateCheckResponse>;

  triggerChallenge(tokenSerial: string): Observable<TriggerChallengeResponse>;

  authenticatePasskey(args?: { isTest?: boolean; onCredentialId?: (id: string) => void }): Observable<AuthResponse>;

  /**
   * Offers the passkeys of the browser in the suggestions of the field with autocomplete="username webauthn"
   * (conditional mediation of WebAuthn), and logs in with the passkey that the user selects there.
   * `onChallenge` gets the validity of the challenge in seconds, so that the caller can abort the request with
   * `signal` before the server refuses the challenge. `onChallengeError` runs if the server gives no challenge.
   * `onCredential` runs when the user selected a passkey, before the answer goes to the server.
   * The observable completes without a value if the browser does not support the autofill, if the server gives no
   * challenge, or if `signal` aborts the request. It fails with the error of the browser if the browser stops the
   * request, for example because the user cancels the user verification, and with the HttpErrorResponse of the
   * server if the server refuses the login. Nothing of this shows a notification.
   */
  authenticatePasskeyWithAutofill(args: {
    signal: AbortSignal;
    onChallenge: (validitySeconds: number) => void;
    onChallengeError: () => void;
    onCredential: () => void;
  }): Observable<AuthResponse>;

  authenticateWebAuthn(args: {
    signRequest: WebAuthnSignRequest;
    transaction_id: string;
    username: string;
    realm?: string;
    isTest?: boolean;
  }): Observable<AuthResponse>;

  pollTransaction(transactionId: string): Observable<boolean>;

  pollTransactionStatus(transactionId: string): Observable<ChallengeStatus>;
}

@Injectable({
  providedIn: "root"
})
export class ValidateService implements ValidateServiceInterface {
  private readonly authService: AuthServiceInterface = inject(AuthService);
  private readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  private readonly base64Service: Base64ServiceInterface = inject(Base64Service);
  private readonly authenticationService: AuthServiceInterface = inject(AuthService);
  private readonly http = inject(HttpClient);

  private baseUrl = environment.proxyUrl + "/validate/";

  /**
   * Checks the value against the token. With a transaction ID, the value is the response to an open challenge of the
   * token, and the server does not check the PIN.
   */
  testToken(
    tokenSerial: string,
    otpOrPinToTest: string,
    otponly?: string,
    transactionId?: string
  ): Observable<ValidateCheckResponse> {
    const headers = this.authService.getHeaders();
    return this.http
      .post<ValidateCheckResponse>(
        `${this.baseUrl}check`,
        {
          serial: tokenSerial,
          pass: otpOrPinToTest,
          otponly: otponly,
          transaction_id: transactionId
        },
        { headers }
      )
      .pipe(
        catchError((error: HttpErrorResponse) => {
          console.error("Failed to test token.", error);
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@validate.failedToTestToken:Failed to test token. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        })
      );
  }

  /**
   * Asks the server to create a challenge for the token, without the PIN of the token. The admin needs the
   * triggerchallenge right. The server only creates a challenge if the token is active and supports
   * challenge-response.
   */
  triggerChallenge(tokenSerial: string): Observable<TriggerChallengeResponse> {
    const headers = this.authService.getHeaders();
    return this.http
      .post<TriggerChallengeResponse>(`${this.baseUrl}triggerchallenge`, { serial: tokenSerial }, { headers })
      .pipe(
        catchError((error: HttpErrorResponse) => {
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@validate.failedToTriggerChallenge:Failed to trigger a challenge. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        })
      );
  }

  authenticatePasskey(args?: { isTest?: boolean; onCredentialId?: (id: string) => void }): Observable<AuthResponse> {
    if (!window.PublicKeyCredential) {
      this.notificationService.error(
        $localize`:@@token.webauthnNotSupported:WebAuthn is not supported by this browser.`
      );
      return throwError(() => new Error("WebAuthn is not supported by this browser."));
    }
    return from(PublicKeyCredential.isConditionalMediationAvailable()).pipe(
      switchMap(() => {
        return this.http.post<PasskeyInitResponse>(`${this.baseUrl}initialize`, {
          type: "passkey"
        });
      }),
      switchMap((initResponse) => {
        const data = initResponse.detail.passkey;
        // The server requires user verification for a login with a passkey; testing a token uses the policy value
        const userVerification: UserVerificationRequirement = args?.isTest
          ? ((data.user_verification as UserVerificationRequirement) ?? "preferred")
          : "required";
        return from(
          navigator.credentials.get({
            publicKey: {
              challenge: Uint8Array.from(data.challenge, (c: string) => c.charCodeAt(0)),
              rpId: data.rpId,
              userVerification: userVerification
            }
          })
        ).pipe(
          switchMap((credential) => {
            const pkCredential = credential as PublicKeyCredential;
            args?.onCredentialId?.(pkCredential.id);
            const params = this.passkeyCheckParams(data.transaction_id, pkCredential);
            return args?.isTest
              ? this.http.post<AuthResponse>(`${this.baseUrl}check`, params)
              : this.authenticationService.authenticate(params);
          })
        );
      }),
      catchError((error: HttpErrorResponse) => {
        console.error("Error during passkey authentication", error);
        if (!isBrowserNotAllowedError(error)) {
          const errorMessage = error.error?.result?.error?.message || error.message || "Error during authentication";
          this.notificationService.error(errorMessage);
        }
        return throwError(() => error);
      })
    );
  }

  authenticatePasskeyWithAutofill(args: {
    signal: AbortSignal;
    onChallenge: (validitySeconds: number) => void;
    onChallengeError: () => void;
    onCredential: () => void;
  }): Observable<AuthResponse> {
    if (typeof window.PublicKeyCredential?.isConditionalMediationAvailable !== "function") {
      return EMPTY;
    }
    return from(PublicKeyCredential.isConditionalMediationAvailable()).pipe(
      switchMap((available) => {
        if (!available) {
          return EMPTY;
        }
        return this.http.post<PasskeyInitResponse>(`${this.baseUrl}initialize`, { type: "passkey" }).pipe(
          catchError((error: HttpErrorResponse) => {
            // The passkey login button shows the error. The caller of the autofill decides when to try again.
            console.error("Failed to get a passkey challenge for the autofill of the username field.", error);
            args.onChallengeError();
            return EMPTY;
          })
        );
      }),
      switchMap((initResponse) => {
        const data = initResponse.detail.passkey;
        args.onChallenge(data.validity_time ?? 0);
        return from(
          navigator.credentials.get({
            mediation: "conditional",
            signal: args.signal,
            publicKey: {
              challenge: Uint8Array.from(data.challenge, (c: string) => c.charCodeAt(0)),
              rpId: data.rpId,
              // The server requires user verification for a login with a passkey
              userVerification: "required"
            }
          })
        ).pipe(
          catchError((error: unknown) =>
            error instanceof DOMException && error.name === "AbortError" ? EMPTY : throwError(() => error)
          ),
          switchMap((credential) => {
            args.onCredential();
            return this.authenticationService.authenticate(
              this.passkeyCheckParams(data.transaction_id, credential as PublicKeyCredential)
            );
          })
        );
      })
    );
  }

  authenticateWebAuthn(args: {
    signRequest: WebAuthnSignRequest;
    transaction_id: string;
    username: string;
    realm?: string;
    isTest?: boolean;
  }): Observable<AuthResponse> {
    if (!window.PublicKeyCredential) {
      this.notificationService.error(
        $localize`:@@token.webauthnNotSupported:WebAuthn is not supported by this browser.`
      );
      return throwError(() => new Error("WebAuthn is not supported by this browser."));
    }

    try {
      const signRequest = args.signRequest;

      const publicKey: PublicKeyCredentialRequestOptions = {
        challenge: this.base64Service.webAuthnBase64DecToArr(signRequest.challenge) as BufferSource,
        allowCredentials: signRequest.allowCredentials.map((cred) => ({
          ...cred,
          type: cred.type ?? ("public-key" as PublicKeyCredentialType),
          id: this.base64Service.webAuthnBase64DecToArr(cred.id) as BufferSource
        })),
        rpId: signRequest.rpId,
        userVerification: signRequest.userVerification,
        timeout: signRequest.timeout
      };

      return from(navigator.credentials.get({ publicKey })).pipe(
        switchMap((credential) => {
          const pkCredential = credential as PublicKeyCredential;
          const response = pkCredential.response as AuthenticatorAssertionResponse;
          const finalParams = {
            transaction_id: args.transaction_id,
            username: args.username,
            ...(args.realm && { realm: args.realm }),
            credential_id: pkCredential.id, // This is already base64url encoded
            authenticatorData: this.base64Service.webAuthnBase64EncArr(response.authenticatorData),
            clientDataJSON: this.base64Service.webAuthnBase64EncArr(response.clientDataJSON),
            signature: this.base64Service.webAuthnBase64EncArr(response.signature),
            userHandle: response.userHandle
              ? this.base64Service.utf8ArrToStr(new Uint8Array(response.userHandle))
              : null
          };

          return args?.isTest
            ? this.http.post<AuthResponse>(`${this.baseUrl}check`, finalParams)
            : this.authenticationService.authenticate(finalParams);
        }),
        catchError((error: HttpErrorResponse) => {
          console.error("Error during WebAuthn authentication", error);
          if (!isBrowserNotAllowedError(error)) {
            const errorMessage =
              error.error?.result?.error?.message || error.message || "Error during WebAuthn authentication";
            this.notificationService.error(errorMessage);
          }
          return throwError(() => error);
        })
      );
    } catch (e) {
      const message = "Invalid WebAuthn challenge data received from server.";
      console.error(message, e);
      this.notificationService.error(message);
      return throwError(() => new Error(message));
    }
  }

  pollTransaction(transactionId: string): Observable<boolean> {
    return this.requestPollTransaction(transactionId).pipe(
      map((response) => response.result?.authentication === "ACCEPT" && response.result?.value === true)
    );
  }

  /** Reports if the user confirmed, declined or cancelled the challenge of the transaction on the device. */
  pollTransactionStatus(transactionId: string): Observable<ChallengeStatus> {
    return this.requestPollTransaction(transactionId).pipe(
      map((response) => response.detail?.challenge_status ?? "pending")
    );
  }

  private passkeyCheckParams(transactionId: string, credential: PublicKeyCredential): PasskeyCheckParams {
    const response = credential.response as AuthenticatorAssertionResponse;
    return {
      transaction_id: transactionId,
      credential_id: credential.id,
      authenticatorData: this.base64Service.bytesToBase64(new Uint8Array(response.authenticatorData)),
      clientDataJSON: this.base64Service.bytesToBase64(new Uint8Array(response.clientDataJSON)),
      signature: this.base64Service.bytesToBase64(new Uint8Array(response.signature)),
      userHandle: this.base64Service.bytesToBase64(new Uint8Array(response.userHandle!))
    };
  }

  private requestPollTransaction(transactionId: string): Observable<PollTransactionResponse> {
    const headers = this.authService.getHeaders();
    return this.http
      .get<PollTransactionResponse>(`${this.baseUrl}polltransaction`, {
        params: {
          transaction_id: transactionId
        },
        headers
      })
      .pipe(
        catchError((error: HttpErrorResponse) => {
          console.error("Failed to poll transaction.", error);
          const message = error.error?.result?.error?.message || "Polling for transaction failed.";
          this.notificationService.error(message);
          return throwError(() => error);
        })
      );
  }
}
