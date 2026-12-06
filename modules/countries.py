"""Country codes matched to the game's numbered flag textures."""

_ROWS = [
    ['Tây Ban Nha', 'Ý', 'Đức', 'Hà Lan', 'Croatia', 'Brazil', 'Argentina', 'Séc', 'Bồ Đào Nha', 'Thổ Nhĩ Kỳ'],
    ['Pháp', 'Nga', 'Cameroon', 'Anh', 'Scotland', 'Hy Lạp', 'Ghana', 'Ai Cập', 'Uruguay', 'Bờ Biển Ngà'],
    ['Mexico', 'Paraguay', 'Nigeria', 'Niger', 'Hoa Kỳ', 'Colombia', 'Ba Lan', 'Thụy Điển', 'Bắc Ireland', 'Nhật Bản'],
    ['Ma Rốc', 'Ireland', 'Úc', 'Chile', 'Tunisia', 'Senegal', 'Iran', 'Ả Rập Xê Út', 'Hàn Quốc', 'Ecuador'],
    ['Xứ Wales', 'Honduras', 'Venezuela', 'Nam Phi', 'Costa Rica', 'Trinidad và Tobago', 'Canada', 'Trung Quốc', 'Jamaica', 'Triều Tiên'],
    ['Barbados', 'Ấn Độ', 'Bỉ', 'Thụy Sĩ', 'Đan Mạch', 'Bulgaria', 'Togo', 'Na Uy', 'Slovakia', 'Israel'],
    ['Ukraine', 'Peru', 'Mali', 'Romania', 'Guinea', 'Serbia', 'Montenegro', 'Bosnia và Herzegovina', 'Iceland', 'Algeria'],
    ['Hungary', 'Albania', 'CHDC Congo', 'Áo', 'Phần Lan', 'Malta', 'Sierra Leone', 'Pakistan', 'Nam Tư (cờ lịch sử)', 'New Zealand'],
    ['Georgia', 'Grenada', 'Bắc Macedonia', 'Latvia', 'Somalia', 'Oman', 'Slovenia', 'Angola', 'Belarus', 'Lithuania'],
    ['Kenya', 'Cabo Verde', 'Guadeloupe', 'Uganda', 'Gabon', 'Burkina Faso', 'Guatemala', 'Liberia', 'Bolivia', 'Gambia'],
    ['Zimbabwe', 'El Salvador', 'Haiti', 'Cuba', 'Saint Kitts và Nevis', 'Puerto Rico', 'Armenia', 'Estonia', 'Burundi', 'Tanzania'],
    ['Síp', 'Moldova', 'Quần đảo Faroe', 'Kosovo', 'Saint Vincent và Grenadines', 'Bermuda', 'Syria', 'Uzbekistan', 'Panama', 'Kazakhstan'],
    ['San Marino', 'CHDC Congo (mã 121)', 'Kuwait', 'Liechtenstein', 'Azerbaijan', 'Luxembourg', 'Libya', 'Zambia', 'Guyana', 'Antigua và Barbuda'],
    ['Iraq', 'Jordan', 'Qatar', 'Bahrain', 'New Caledonia', 'Tahiti (Polynesia thuộc Pháp)', 'Thái Lan', 'Việt Nam', 'Malaysia', 'Indonesia'],
    ['Các Tiểu vương quốc Ả Rập Thống nhất', 'Singapore', 'Hồng Kông', 'Liên Xô (cờ lịch sử)', 'Bangladesh', 'Cộng hòa Congo', 'Mozambique', 'Curaçao', 'Philippines', 'Mauritania'],
    ['Myanmar', 'Kyrgyzstan', 'Lào', 'Benin', 'Chad', 'Belize', 'Sri Lanka', 'Liban', 'Nepal', 'Yemen'],
    ['Bahamas', 'Bhutan', 'Botswana', 'Campuchia', 'Dominica', 'Cộng hòa Dominica', 'Fiji', 'Madagascar', 'Mauritius', 'Mông Cổ'],
    ['Montserrat', 'Namibia', 'Nicaragua', 'Rwanda', 'Seychelles', 'Eswatini', 'Vương quốc Anh', 'Cộng hòa Trung Phi', 'Guinea Xích Đạo', 'Suriname'],
    ['Comoros', 'Palestine', 'Guinea-Bissau', 'Nam Sudan', 'Maldives', 'Afghanistan', 'Samoa thuộc Mỹ', 'Andorra', 'Anguilla', 'Aruba'],
    ['Quần đảo Virgin thuộc Anh', 'Brunei', 'Quần đảo Cayman', 'Đài Loan', 'Quần đảo Cook', 'Djibouti', 'Eritrea', 'Ethiopia', 'Gibraltar', 'Guam'],
    ['Lesotho', 'Ma Cao', 'Malawi', 'Samoa', 'São Tomé và Príncipe', 'Quần đảo Solomon', 'Saint Lucia', 'Sudan', 'Tajikistan', 'Timor-Leste'],
    ['Tonga', 'Turkmenistan', 'Quần đảo Turks và Caicos (mã 212)', 'Quần đảo Virgin thuộc Mỹ', 'Vanuatu'],
]

COUNTRIES = {10 * row + column: name for row, names in enumerate(_ROWS) for column, name in enumerate(names)}
