# NF1 Oracle | Private YouTube review queue

## Choose a destination

For the least manual work, use a narrated MP4 with no music and review it in desktop Studio before release. [8][9]
For mobile Shorts music and text-to-speech, import a silent MP4 from your phone instead: drafts live on the device, and voice generation uses editor text, not a caption upload. [1][2][11]

## Test today without a developer project

1. Sign into the intended owner account at https://www.youtube.com/channel_switcher and choose Create a new channel, NF1 Oracle, and an available handle. [7]
2. Open https://studio.youtube.com and check the selected channel.
3. Choose Create → Upload videos and select `~/NF1-Oracle/out/D/D-voice.mp4` for a private trial; its 30-second portrait format qualifies as a Short. [12]
4. Use “What is NF1 haploinsufficiency?” as the title, review `sources.txt` for the description, and answer the audience and disclosure questions for this video.
5. Set Visibility → Private, save and confirm Private in Content. [9]
6. Open Subtitles → video → English → Add → Upload file → With timing and choose `out/D/captions.srt`. [11]
7. To add Studio music, open Content → video → Editor → Audio → Add, preview the balance, then save only if satisfied. [8]
8. Watch the processed video, check pronunciation, scientific context and captions, and leave it private until approved. [9]

## Prepare automatic private uploads

1. Create a project named NF1 Oracle in https://console.cloud.google.com/projectcreate and enable YouTube Data API v3 at https://console.cloud.google.com/apis/library/youtube.googleapis.com in that project. [3]
2. Open Google Auth Platform → Branding → Get started, enter app name and contact emails, choose External for a personal account, and add the owner email under Audience → Test users. [10]
3. In Data Access, select `https://www.googleapis.com/auth/youtube.upload` for uploads; add `https://www.googleapis.com/auth/youtube.readonly` for channel and video verification. [3][10]
4. In Clients → Create client → Desktop app, name it NF1 Oracle Desktop and download the JSON. [6]
5. Store it privately outside the studio folder, for example `~/.config/nf1-oracle/client_secret.json` (directory mode 700, file mode 600); never include credentials or tokens in a distributed archive.
6. Once an uploader exists, authorize it on this computer in the browser as the NF1 Oracle channel, and protect its offline refresh token. [3][6]
7. External Testing refresh tokens for YouTube scopes expire after seven days; for ongoing use review production and verification requirements before reauthorizing. [5]

## Required implementation, not an installed command

The existing renderer takes prepared cuts, not arbitrary questions.
The missing entry point should accept a question, retrieve supporting accepted claims, stop for insufficient or contradictory evidence, write five educational scenes, assign a topic palette, render voice-only and silent exports, and check the output.
Match the authorized channel ID against the expected ID before uploading; set `status.privacyStatus=private` explicitly, omit scheduling and use `notifySubscribers=false`. [4]
Save the returned video ID, verify privacy and processing on that exact ID, and return the Studio link plus local captions and sources without duplicating uploads on retries. [3][4]
Keep release manual and separate from upload. [9]

## Sources

[1] https://support.google.com/youtube/answer/10343433/upload-shorts-on-youtube
[2] https://support.google.com/youtube/answer/16215842
[3] https://developers.google.com/youtube/v3/guides/uploading_a_video
[4] https://developers.google.com/youtube/v3/docs/videos/insert
[5] https://developers.google.com/identity/protocols/oauth2
[6] https://developers.google.com/identity/protocols/oauth2/native-app
[7] https://support.google.com/youtube/answer/1646861?hl=en
[8] https://support.google.com/youtube/answer/94316?hl=en
[9] https://support.google.com/youtube/answer/157177?hl=en-gb
[10] https://developers.google.com/workspace/guides/configure-oauth-consent
[11] https://support.google.com/youtube/answer/2734796
[12] https://support.google.com/youtube/answer/15424877?hl=en
