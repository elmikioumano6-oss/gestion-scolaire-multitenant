from pathlib import Path
p=Path("views/parent_space.py")
lines=p.read_text(encoding="utf-8").splitlines()
i=next(k for k,l in enumerate(lines) if "if not enfants_list:" in l)
j=next(k for k in range(i+1,len(lines)) if "noms_enfants =" in l)
fix=["        if not enfants_list:","            if role_actuel in ROLES_STAFF_APERCU or is_super_admin:","                st.warning("Aucun \u00e9l\u00e8ve n\u2019est enregistr\u00e9 dans cet \u00e9tablissement.")","            else:","                st.warning("Aucun enfant n\u2019est actuellement rattach\u00e9 \u00e0 votre compte parent.")","            return",""]
lines[i:j]=fix
p.write_text("\n".join(lines)+"\n",encoding="utf-8")
print("FIXED_FILE")
