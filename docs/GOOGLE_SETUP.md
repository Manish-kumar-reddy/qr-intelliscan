# Connecting Google Sheets and Google Forms to QR IntelliScan

**Workflow:**

1. An employee submits the Google Form.
2. The response appears in a private Google Sheet.
3. An admin imports the sheet, then reviews and fixes the rows.
4. The admin approves.
5. QR IntelliScan creates the employee profiles, logins (with temporary passwords), QR codes and ID cards.

Time needed: about 15 minutes. No billing account and no paid plan is involved. Steps marked 🔐 happen in **your**
Google account, so only you can do them. QR IntelliScan never sees your Google password.

What QR IntelliScan gets:
- a *service account*: a robot Google identity that can read **only** the sheets you share with it, read-only;
- no public links;
- no access to the rest of your Drive.

---

## Part A: Service account (one time)

### A1. 🔐 Create a Google Cloud project
1. Open <https://console.cloud.google.com/projectcreate> and sign in with the Google account that will own the
   form.
2. Project name: `qr-intelliscan`, then **Create**.
3. If you are asked to set up billing, skip it. The Sheets and Drive APIs are free and do not need billing.

### A2. 🔐 Enable the APIs
With the new project selected in the top bar:
1. Open <https://console.cloud.google.com/apis/library/sheets.googleapis.com> and click **Enable**.
2. Optional, only if your form collects profile photos: open
   <https://console.cloud.google.com/apis/library/drive.googleapis.com> and click **Enable**.

### A3. 🔐 Create the service account and its key
1. Open <https://console.cloud.google.com/iam-admin/serviceaccounts/create>.
2. Name it `qr-intelliscan-importer`, then **Create and continue**.
3. **Skip** the "Grant this service account access" step (no roles are needed), then **Done**.
4. Click the new service account, then **Keys → Add key → Create new key → JSON → Create**. A `.json` file
   downloads.
   - If Google says *"Service account key creation is disabled"*, your Google Workspace organisation blocks keys.
     A Workspace admin must allow it for this project (policy `iam.disableServiceAccountKeyCreation`), or you can
     use a personal Gmail account for the form and sheet.
5. Copy the service account's e-mail (it looks like
   `qr-intelliscan-importer@<project>.iam.gserviceaccount.com`). You will share sheets with it.

### A4. Put the key where QR IntelliScan looks for it
In Terminal (replace the file name with the one you downloaded):

```bash
mkdir -p ~/.config/qr-intelliscan
mv ~/Downloads/qr-intelliscan-*.json ~/.config/qr-intelliscan/service-account.json
chmod 600 ~/.config/qr-intelliscan/service-account.json
```

That is the default location, so `backend/.env` needs no change. To keep the key somewhere else, set
`GOOGLE_SERVICE_ACCOUNT_FILE=/full/path/to/key.json` in `backend/.env`.

- Never put the key inside the project folder, e-mail it, or commit it.
- The ZIP export excludes it, and the app warns you if the file is inside the project or readable by other users.

### A5. Check the key works (real Google sign-in)

```bash
cd ~/Downloads/qr-intelliscan/backend && .venv/bin/python -m scripts.sheets_check
```

You should see `OK  Google issued an access token`. Then restart the backend. In **Employees → Bulk import**, the
Google Sheets card now shows *"Read a sheet shared with …"*.

---

## Part B: Test with the sample employee sheet

1. 🔐 Open <https://sheets.new>, then **File → Import → Upload** and choose
   `docs/sample-employees.xlsx` (fictional people on `example.com`). Choose **Replace spreadsheet**.
2. 🔐 Click **Share**, paste the service account e-mail, choose **Viewer**, untick *Notify people*, and click
   **Share**. Leave *General access* as **Restricted**: the sheet does not need to be public.
3. Copy the sheet's link from the address bar and run:

   ```bash
   .venv/bin/python -m scripts.sheets_check "<sheet link>"            # read + validate
   .venv/bin/python -m scripts.sheets_check "<sheet link>" --approve  # full approval on a THROWAWAY database copy
   ```

   Expected result: 7 rows, of which 5 are new, 1 has an invalid e-mail and 1 is a duplicate. With `--approve`,
   5 employees, logins, QR codes and ID cards are created **in a temporary copy**. Your real data is not changed.
4. In the app, open **Employees → Bulk import → Google Sheets**, paste the link, and click **Test connection to this
   sheet**, then **Read sheet**. Map the columns, fix or skip the two bad rows, and approve. Only do this step if
   you want the sample people in your real data; otherwise stop after the preview.

---

## Part C: The employee onboarding Google Form

### C1. 🔐 Create the form (choose one way)
- **Automatic** (recommended):
  1. Open <https://script.google.com>, click **New project**, and replace the code with the contents of
     `docs/google-form-setup.gs`.
  2. Click **Run** and approve the permissions for your account. The script creates only one form and one sheet in
     your Drive.
  3. The **Execution log** prints three links: the form for employees, the form editor, and the response sheet.
- **Manual**: at <https://forms.new>, add short-answer questions titled *Full name*, *Email address*, *Phone number*,
  *Designation*, *Department*, *Branch*, *Joining date* (Date question) and *Employee ID (if already assigned)*. Make
  the first five required. **Never add a password question.**

### C2. 🔐 Link the responses to a sheet
If you used the script, this is already done. Otherwise, in the form editor open **Responses → Link to Sheets →
Create a new spreadsheet**.

### C3. 🔐 Share the response sheet with the service account
Open the response sheet, click **Share**, add the service account e-mail as **Viewer**, and keep access
**Restricted**.

### C4. 🔐 Optional: profile photos
1. In the form, add **File upload** (images only, 1 file, 5 MB). Respondents then have to sign in with Google.
2. Share the form's upload folder (in Drive, it is named after the form) with the service account as **Viewer**,
   and make sure the Drive API (step A2) is enabled.

### C5. Day-to-day use
1. Send the form link (**Send → link**) to new employees. Submitting it **creates nothing** in QR IntelliScan.
2. When responses arrive, go to **Employees → Bulk import → Google Form responses**, paste the response-sheet link,
   and choose the worksheet *Form Responses 1*.
3. Review the preview. Duplicates and existing employees are flagged, and nothing is overwritten unless you choose
   *Update*. Then approve.
4. The summary shows each new login's temporary password **once**: print the slips or copy them. Download the QR
   codes and the ID cards (PNG files plus an A4 PDF). Employees must change the password at first sign-in, and it
   expires after 7 days.
5. Re-importing the same sheet later is safe: rows already imported are recognised and skipped.

---

## Troubleshooting

| Message | Fix |
|---|---|
| *Not connected yet* | The key file is missing. Repeat A4, then click **Check again** in the import wizard (or restart the backend). |
| *The Google Sheets API is not enabled for your Google Cloud project* | Open the link in the message, click **Enable**, wait 1 to 2 minutes, then retry. |
| *No access. Share the sheet with … as Viewer* | Share the sheet with exactly the e-mail shown. Sharing with your own account is not enough. |
| *Google rejected the service-account key (invalid_grant)* | The key was deleted or disabled. Create a new JSON key (A3) and replace the file (A4). |
| *Spreadsheet or worksheet not found* | Paste the full `https://docs.google.com/spreadsheets/d/…` link, not the form link. |
| *Google Sheets rate limit reached* | Wait a minute. The free quota is generous for imports. |

Without Google at all, you can still download any sheet with **File → Download → .xlsx or .csv** and upload it in
the wizard. It goes through the same validation and approval.
