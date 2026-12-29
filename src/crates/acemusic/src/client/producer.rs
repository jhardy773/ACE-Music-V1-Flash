//! Producer fork CLI workflows: Style DNA catalog/blender and overnight batch seed sweeps.
use super::*;

impl Client<'_> {
    pub(super) fn styles(&self) -> Result<()> {
        if let Some(primary) = self.option("compose") {
            let blend_specs: Vec<String> = self
                .args
                .try_get_many::<String>("blend")
                .ok()
                .flatten()
                .map(|vals| vals.cloned().collect())
                .unwrap_or_default();
            let blends = acemusic::style_dna::parse_blends(&blend_specs)?;
            let composed = acemusic::style_dna::compose(
                primary,
                &blends,
                self.option("notes"),
                self.args.try_get_one::<f64>("bpm").ok().flatten().copied(),
                self.option("key"),
                self.flag("instrumental"),
                self.flag("abc"),
                true,
            )?;
            let mut text = format!(
                "Style DNA : {}\nBPM / Key : {} BPM · {}\nCaption   : {}",
                primary,
                composed["bpm"],
                composed["keyscale"].as_str().unwrap_or("auto"),
                composed["caption"].as_str().unwrap_or("")
            );
            if let Some(abc) = composed["abc_template"].as_str().filter(|s| !s.is_empty()) {
                text.push_str("\n\nABC Score :\n");
                text.push_str(abc);
            }
            self.emit(&composed, text)?;
            return Ok(());
        }
        let items = acemusic::style_dna::list(self.option("family"), self.option("query"));
        let records: Vec<Vec<String>> = items
            .iter()
            .map(|p| {
                vec![
                    string(&p["id"]).into(),
                    string(&p["family"]).into(),
                    string(&p["era"]).into(),
                    format!("{} BPM", p["default_bpm"]),
                    string(&p["name"]).into(),
                ]
            })
            .collect();
        let text = table(&["ID", "FAMILY", "ERA", "BPM", "NAME"], records);
        self.emit(&json!({"presets": items}), text)?;
        Ok(())
    }

    pub(super) fn sweep(&self) -> Result<()> {
        let count = self
            .args
            .try_get_one::<u64>("seeds")
            .ok()
            .flatten()
            .copied()
            .unwrap_or(4);
        let out_dir = self
            .option("output")
            .map(PathBuf::from)
            .unwrap_or_else(|| {
                std::env::current_dir()
                    .unwrap_or_else(|_| PathBuf::from("."))
                    .join("auditions")
            });
        let abs_out = if out_dir.is_absolute() {
            out_dir
        } else {
            std::env::current_dir()?.join(out_dir)
        };
        fs::create_dir_all(&abs_out)?;

        let (description, raw_caption, title_label) = if let Some(style_id) =
            self.option("style-dna")
        {
            let blend_specs: Vec<String> = self
                .args
                .try_get_many::<String>("blend")
                .ok()
                .flatten()
                .map(|vals| vals.cloned().collect())
                .unwrap_or_default();
            let blends = acemusic::style_dna::parse_blends(&blend_specs)?;
            let composed = acemusic::style_dna::compose(
                style_id,
                &blends,
                self.option("description"),
                None,
                None,
                false,
                self.flag("abc"),
                true,
            )?;
            (
                composed["caption"].as_str().unwrap_or("").to_string(),
                true,
                format!("Sweep · {style_id}"),
            )
        } else {
            let desc = self
                .option("description")
                .context("Provide a description or --style-dna for sweep")?;
            (desc.to_string(), self.flag("raw-caption"), "ACE Music Seed Sweep".into())
        };

        let lyrics = self.lyrics(None, true)?;
        let duration = self
            .args
            .try_get_one::<f64>("duration")
            .ok()
            .flatten()
            .copied();
        let mastering = self.option("mastering").unwrap_or("streaming");
        let base_seed = self
            .args
            .try_get_one::<i64>("seed")
            .ok()
            .flatten()
            .copied()
            .unwrap_or_else(|| (rand::random::<u32>() % 1_000_000) as i64);

        self.ensure()?;
        let mut takes = Vec::new();
        for idx in 0..count {
            let seed = base_seed + idx as i64;
            if !self.quiet && !self.json {
                eprintln!("[{}/{}] Generating seed {seed}…", idx + 1, count);
            }
            let mut req = json!({
                "caption": description,
                "lyrics": lyrics,
                "abc": self.flag("abc"),
                "music": true,
                "streaming": false,
                "seed": seed,
            });
            if raw_caption {
                req["raw_caption"] = json!(true);
            }
            if let Some(d) = duration {
                req["duration"] = json!(d);
            }
            let created = self.post("/api/sessions", req)?;
            let key = id(&created)?.to_string();
            let status = self.follow(&key, true)?;
            if status != "complete" && status != "stopped" {
                continue;
            }
            let wav_path = abs_out.join(format!("take_{:02}_seed{}.wav", idx + 1, seed));
            let endpoint = format!("/api/sessions/{key}/wav?mastering={mastering}");
            let mut file = fs::File::create(&wav_path)?;
            self.service.download(&endpoint, &mut file)?;
            let mut score_body = json!({});
            if let Some(d) = duration {
                score_body["target_duration"] = json!(d);
            }
            let metrics = self.post(&format!("/api/sessions/{key}/score-take"), score_body)?;
            takes.push(json!({
                "id": key,
                "seed": seed,
                "loop_depth": 2,
                "file": wav_path.to_string_lossy(),
                "metrics": metrics,
            }));
        }

        let sheet = self.post(
            "/api/audition-sheet",
            json!({
                "out_dir": abs_out.to_string_lossy(),
                "title": title_label,
                "takes": takes,
            }),
        )?;
        let result = json!({
            "audition_html": sheet["html"],
            "audition_json": sheet["json"],
            "count": takes.len(),
            "takes": takes,
        });
        self.emit(
            &result,
            format!(
                "Audition sheet  {} ({} takes ranked)",
                sheet["html"].as_str().unwrap_or(""),
                takes.len()
            ),
        )?;
        Ok(())
    }
}
