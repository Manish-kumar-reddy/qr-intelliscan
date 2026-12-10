/**
 * QR IntelliScan - creates the employee onboarding Google Form and its private response sheet.
 *
 * How to use (about 2 minutes):
 *   1. Open https://script.google.com -> New project, paste this file, click Run (function: createOnboardingForm).
 *   2. Approve the permissions for YOUR Google account (it only creates a form and a sheet in your Drive).
 *   3. The execution log prints the form link (send to new employees) and the response-sheet link.
 *   4. Import: share the response sheet with the QR IntelliScan service account as Viewer and paste its link in
 *      Employees -> Bulk import -> Google Form responses (or download it as CSV/Excel and upload it).
 *
 * The form never asks for a password. Submitting it does not create an account - an administrator must approve
 * each response in QR IntelliScan's import preview.
 */
function createOnboardingForm() {
  var form = FormApp.create('Employee onboarding - QR IntelliScan');
  form.setDescription('Please enter your details exactly as they should appear on your employee ID card. ' +
    'Do not enter any password here - you will receive sign-in details from the administrator.');
  form.setCollectEmail(false);
  form.setLimitOneResponsePerUser(false);

  form.addTextItem().setTitle('Full name').setRequired(true);
  form.addTextItem().setTitle('Email address').setRequired(true)
    .setValidation(FormApp.createTextValidation().requireTextIsEmail().build());
  form.addTextItem().setTitle('Phone number').setRequired(false)
    .setValidation(FormApp.createTextValidation().requireTextMatchesPattern('^\\+?[0-9 ()-]{7,20}$')
      .setHelpText('Digits, spaces, + ( ) - only').build());
  form.addTextItem().setTitle('Designation').setRequired(true);
  form.addTextItem().setTitle('Department').setRequired(true);
  form.addTextItem().setTitle('Branch').setRequired(false);
  form.addDateItem().setTitle('Joining date').setRequired(false);
  form.addTextItem().setTitle('Employee ID (if already assigned)').setRequired(false);
  // Profile photo: Google Forms file uploads require respondents to sign in with a Google account.
  // Add it manually in the form editor if you need it: Add question -> File upload -> title "Profile photo",
  // allow only Images, max 1 file, 5 MB. Then share the upload folder with the service account (Viewer).

  var sheet = SpreadsheetApp.create('Employee onboarding responses');
  form.setDestination(FormApp.DestinationType.SPREADSHEET, sheet.getId());

  Logger.log('Form for employees: ' + form.getPublishedUrl());
  Logger.log('Edit form:          ' + form.getEditUrl());
  Logger.log('Response sheet:     ' + sheet.getUrl());
}
