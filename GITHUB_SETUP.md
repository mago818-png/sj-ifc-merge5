# How to get your IFCmerge.exe via GitHub Actions

## Steps (takes ~8 minutes, all free)

### 1. Create a free GitHub account
Go to https://github.com and sign up if you don't have one.

### 2. Create a new repository
- Click the **+** button (top right) → **New repository**
- Name it: `ifcmerge`
- Set to **Private** if you prefer
- Click **Create repository**

### 3. Upload the files
On the new repo page, click **uploading an existing file** and drag in
the entire contents of this folder (all files and subfolders).

Commit with message: `Initial commit`

### 4. Watch it build automatically
- Click the **Actions** tab in your repo
- You'll see **"Build Windows Installer"** running (yellow spinner)
- Wait ~5–8 minutes

### 5. Download your EXE
- Click the completed workflow run (green checkmark ✓)
- Scroll to the bottom — **Artifacts** section
- Click **IFCmerge-Windows-Installer** to download the `.exe`
- Or click **IFCmerge-Standalone-EXE** for the single-file version

---

Every time you push changes to the code, GitHub rebuilds the EXE automatically.
You can also trigger a manual build anytime via Actions → Run workflow.
