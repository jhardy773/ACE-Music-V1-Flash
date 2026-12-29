//! Saving a song to disk: the audio file, the score file and the printed result.
use super::*;

impl Client<'_> {
    pub(super) fn audio_target(&self, title: &str, key: &str) -> Result<(String, String)> {
        let kind = self
            .option("format")
            .map(str::to_string)
            .unwrap_or_else(|| {
                self.option("output")
                    .filter(|p| *p != "-")
                    .map(|p| {
                        Path::new(p)
                            .extension()
                            .unwrap_or_default()
                            .to_string_lossy()
                            .to_lowercase()
                    })
                    .unwrap_or_else(|| "flac".into())
            });
        // AAC files carry the .m4a extension; accept .aac as the same request.
        let kind = if kind == "aac" {
            "m4a".to_string()
        } else {
            kind
        };
        if !["flac", "mp3", "wav", "m4a", "opus", "ogg"].contains(&kind.as_str()) {
            bail!("Unknown audio format '{kind}': use flac, mp3, wav, m4a, opus or ogg");
        }
        if let Some(output) = self.option("output") {
            return Ok((output.into(), kind));
        }
        if !io::stdout().is_terminal() && !self.json {
            return Ok(("-".into(), kind));
        }
        let mut name = String::new();
        let mut replacing = false;
        for c in title.chars() {
            if "\\/:*?\"<>|".contains(c) {
                if !replacing {
                    name.push(' ');
                }
                replacing = true;
            } else {
                name.push(c);
                replacing = false;
            }
        }
        let name = if name.trim().is_empty() {
            short(key)
        } else {
            name.trim().to_string()
        };
        Ok((format!("{name}.{kind}"), kind))
    }

    pub(super) fn save_audio(&self, key: &str, output: &str, kind: &str) -> Result<String> {
        let mut params = Vec::new();
        if let Some(mastering) = self.option("mastering") {
            params.push(format!("mastering={mastering}"));
        }
        if self.flag("tag") {
            params.push("tag=1".into());
        }
        if let Some(artist) = self.option("artist") {
            let encoded = percent_encoding::utf8_percent_encode(
                artist,
                percent_encoding::NON_ALPHANUMERIC,
            );
            params.push(format!("artist={encoded}"));
        }
        let endpoint = if params.is_empty() {
            format!("/api/sessions/{key}/{kind}")
        } else {
            format!("/api/sessions/{key}/{kind}?{}", params.join("&"))
        };
        if output == "-" {
            let mut stdout = io::stdout().lock();
            self.service.download(&endpoint, &mut stdout)?;
            stdout.flush()?;
            return Ok("-".into());
        }
        let path = Path::new(output);
        if let Some(parent) = path.parent().filter(|p| !p.as_os_str().is_empty()) {
            fs::create_dir_all(parent)?;
        }
        // Do not truncate an existing export unless the request succeeded completely.
        let temp = path.with_file_name(format!(
            ".{}.{}.tmp",
            path.file_name()
                .context("Invalid output path")?
                .to_string_lossy(),
            rand::random::<u64>()
        ));
        let result = (|| -> Result<()> {
            let mut file = fs::OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(&temp)?;
            self.service.download(&endpoint, &mut file)?;
            file.flush()?;
            drop(file);
            fs::rename(&temp, path)?;
            Ok(())
        })();
        if result.is_err() {
            let _ = fs::remove_file(&temp);
        }
        result?;
        Ok(crate::service::canonical(path)?
            .to_string_lossy()
            .into_owned())
    }

    pub(super) fn finish(&self, key: &str, status: &str) -> Result<()> {
        match status {
            "paused" => bail!(
                "Song {} was paused. Continue it with `acemusic resume {}`.",
                short(key),
                short(key)
            ),
            "stopped" => bail!(
                "Song {} was stopped. What was made is kept: `acemusic export {}`.",
                short(key),
                short(key)
            ),
            "complete" => {}
            _ => bail!("Song {} ended as {status}", short(key)),
        }
        let song = self.details(key)?;
        let (output, kind) = self.audio_target(string(&song["title"]), key)?;
        if self.interactive() {
            self.say(format!("  ↓ Exporting {}…", kind.to_uppercase()));
        }
        let path = self.save_audio(key, &output, &kind)?;
        let saved_score = self.save_song_score(&song, &path)?;
        if path != "-" {
            let mut result = json!({
                "id": key,
                "title": song["title"],
                "seconds": song["seconds"],
                "file": path,
                "format": kind,
                "plan": song["plan"],
                "seed": song["seed"],
            });
            let text = Self::export_result(&mut result, &path, saved_score);
            self.emit(&result, text)?;
        }
        Ok(())
    }

    /// Save a score already present in the event log. Exporting audio must never
    /// start transcription or change whether generation requested a score.
    pub(super) fn save_song_score(
        &self,
        song: &Value,
        audio: &str,
    ) -> Result<Option<(String, String)>> {
        let requested =
            self.option("score-output").is_some() || self.option("score-format").is_some();
        let source = string(&song["score"]);
        if source.is_empty() && !requested {
            return Ok(None);
        }
        let kind = score::format(self.option("score-format"), self.option("score-output"))?;
        let target = match self.option("score-output") {
            Some("-") => bail!(
                "--score-output needs a file path; stdout is reserved for the audio or result"
            ),
            Some(path) => PathBuf::from(path),
            None if audio == "-" => {
                if requested {
                    bail!("Set --score-output FILE when audio is written to stdout");
                }
                return Ok(None);
            }
            None => Path::new(audio).with_extension(score::extension(&kind)),
        };
        if audio != "-"
            && crate::service::canonical(&target).ok().as_deref() == Some(Path::new(audio))
        {
            bail!("Audio and score output paths must be different");
        }
        let bytes = score::encode(source, &kind)
            .with_context(|| format!("Audio saved to {audio}; could not export its score"))?;
        let path = score::save(&target, &bytes)?;
        // Binary audio owns stdout; only this mode needs its score path on stderr.
        // File exports report both paths together in the final result.
        if audio == "-" {
            self.say(format!("Score  {path}"));
        }
        Ok(Some((path, kind)))
    }

    pub(super) fn export_result(
        result: &mut Value,
        audio: &str,
        score: Option<(String, String)>,
    ) -> String {
        if let Some((path, kind)) = score {
            result["score_file"] = json!(path);
            result["score_format"] = json!(kind);
            format!("Audio  {audio}\nScore  {path}")
        } else {
            audio.into()
        }
    }

    fn parse_bars(spec: Option<&str>) -> Result<Vec<u64>> {
        let Some(raw) = spec.map(str::trim).filter(|s| !s.is_empty()) else {
            return Ok(vec![4, 8]);
        };
        let mut bars = Vec::new();
        for part in raw.split(',') {
            let n: u64 = part
                .trim()
                .parse()
                .with_context(|| format!("Invalid bar count '{part}': expected positive integer"))?;
            if n == 0 || n > 64 {
                bail!("Bar count {n} must be between 1 and 64");
            }
            bars.push(n);
        }
        Ok(bars)
    }

    pub(super) fn export(&self) -> Result<()> {
        self.ensure()?;
        let key = self.song_id(self.required("song"))?;
        if self.flag("daw-pack") {
            let out_dir = self
                .option("output")
                .map(PathBuf::from)
                .unwrap_or_else(|| std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")));
            let abs_out = if out_dir.is_absolute() {
                out_dir
            } else {
                std::env::current_dir()?.join(out_dir)
            };
            let loop_bars = Self::parse_bars(self.option("loops"))?;
            let payload = json!({
                "out_dir": abs_out.to_string_lossy(),
                "mastering": self.option("mastering").unwrap_or("streaming"),
                "float32": self.flag("float32"),
                "loop_bars": loop_bars,
                "tag": self.flag("tag"),
                "artist": self.option("artist"),
            });
            let manifest = self.post(&format!("/api/sessions/{key}/daw-pack"), payload)?;
            let folder = string(&manifest["folder"]).to_string();
            self.emit(&manifest, format!("DAW Pack  {folder}"))?;
            return Ok(());
        }
        let song = self.details(&key)?;
        let (output, kind) = self.audio_target(string(&song["title"]), &key)?;
        let path = self.save_audio(&key, &output, &kind)?;
        let saved_score = self.save_song_score(&song, &path)?;
        if path != "-" {
            let mut result = json!({"id":key,"file":path,"format":kind});
            let text = Self::export_result(&mut result, &path, saved_score);
            self.emit(&result, text)?;
        }
        Ok(())
    }

    pub(super) fn loops(&self) -> Result<()> {
        self.ensure()?;
        let key = self.song_id(self.required("song"))?;
        let out_dir = self
            .option("output")
            .map(PathBuf::from)
            .unwrap_or_else(|| std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")).join("loops"));
        let abs_out = if out_dir.is_absolute() {
            out_dir
        } else {
            std::env::current_dir()?.join(out_dir)
        };
        let bars = Self::parse_bars(self.option("bars"))?;
        let mut payload = json!({
            "out_dir": abs_out.to_string_lossy(),
            "bars": bars,
            "stems": self.flag("stems"),
            "mastering": self.option("mastering").unwrap_or("raw"),
        });
        if let Some(bpm) = self.args.try_get_one::<f64>("bpm").ok().flatten().copied() {
            payload["bpm"] = json!(bpm);
        }
        if let Some(start_bar) = self
            .args
            .try_get_one::<u64>("start-bar")
            .ok()
            .flatten()
            .copied()
        {
            payload["start_bar"] = json!(start_bar);
        }
        let result = self.post(&format!("/api/sessions/{key}/loops"), payload)?;
        let count = result["loops"].as_array().map_or(0, Vec::len);
        self.emit(
            &result,
            format!("Loops  {} ({} bar set{})", abs_out.display(), count, if count == 1 { "" } else { "s" }),
        )?;
        Ok(())
    }
}
